"""Connect a project to Conduit, test the connection, and list the tools a version may use.

The workspace connection is one Conduit agent for every Tracebase agent; an agent may
have its own instead (app/conduit/agent_routes.py). The client secret is write-only
(responses carry its last four characters) and sealed like model keys. Everyone in
the workspace can read the connection; only admins change or test it (each change is
recorded in settings_events). Demo sessions can't.

Saving tests first: a token and tools/list with the new credentials. A failure comes
back with the field it is about and `can_save_anyway`; the form can then save with
`save_anyway: true` (for a Conduit that is down right now). The secret may be left
out of a save to keep the stored one, but only for the same client ID and the same
gateway URL: the stored secret is never sent to another host.

Changing who calls Conduit (another client ID or gateway, or an agent getting its own
identity) is refused while runs wait on a Conduit decision made through the current
one: their holds are polled and withdrawn with the credentials that made them.
"""

import secrets as _secrets
from typing import Any

from fastapi import APIRouter, Request, status
from pydantic import BaseModel, Field, field_validator

from app.conduit import ConduitHub, ConduitUnavailable, Connection, holds, is_conduit
from app.conduit import urls as conduit_urls
from app.config import get_settings
from app.db import DbConn, DbPool
from app.deps import AdminScope, CurrentScope, Pool, Scope
from app.errors import ApiError
from app.model_keys import _check_base_url, _writer
from app.settings_audit import record
from app.tools import REGISTRY

router = APIRouter(tags=["conduit"])

# The query the Conduit sample relies on: the planted invoice in Conduit's sample corpus.
SAMPLE_QUERY = "INV-5512"


class ConnectionBody(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    web_url: str | None = Field(default=None, max_length=500)
    client_id: str = Field(min_length=1, max_length=200)
    # Left out (or empty): keep the stored secret.
    client_secret: str | None = Field(default=None, max_length=1000)
    # Save even though the test failed (Conduit is down right now, say).
    save_anyway: bool = False

    @field_validator("client_id")
    @classmethod
    def single_token(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ch.isspace() for ch in value):
            raise ValueError("must be a single token without spaces")
        return value

    @field_validator("client_secret")
    @classmethod
    def secret_token(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if len(value) < 8 or any(ch.isspace() for ch in value):
            raise ValueError("must be the whole secret: at least 8 characters, no spaces")
        return value


def hub_of(request: Request) -> ConduitHub:
    hub: ConduitHub | None = request.app.state.models.conduit
    if hub is None:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "conduit_disabled",
            "Conduit connections are disabled on this server (TRACEBASE_SECRETS_KEY is unset).",
        )
    return hub


# Which form field a failed check is about.
FIELD_OF = {
    "conduit_auth_failed": "client_secret",
    "conduit_not_gateway": "url",
    "conduit_unreachable": "url",
    "conduit_blocked": "url",
    "conduit_protocol": "url",
}


def unavailable(exc: ConduitUnavailable, **extra: Any) -> ApiError:
    code = status.HTTP_502_BAD_GATEWAY
    if exc.code in ("conduit_auth_failed", "conduit_not_gateway", "conduit_blocked"):
        code = 422
    if exc.code == "conduit_rate_limited":
        code = 429
    return ApiError(code, exc.code, exc.message, field=FIELD_OF.get(exc.code), extra=extra)


async def checked_urls(body: ConnectionBody) -> tuple[str, str | None, str | None]:
    """(gateway url, web url, notice) or a 422 naming the field."""
    try:
        gateway = conduit_urls.gateway_url(body.url)
        web = conduit_urls.web_url(body.web_url)
    except conduit_urls.UrlProblem as exc:
        raise ApiError(422, "invalid_url", exc.message, field=exc.field) from None
    try:
        url = await _check_base_url(
            gateway.url, allow_private=get_settings().conduit_url_allow_private
        )
    except ApiError as exc:
        message = exc.message.replace("base_url", "The gateway URL")
        if exc.code == "invalid_base_url" and ("private or local" in message or "https" in message):
            message += (
                " For a local Conduit (http, localhost or a private network), the operator"
                " sets CONDUIT_URL_ALLOW_PRIVATE=true."
            )
        raise ApiError(exc.status_code, exc.code, message, field="url") from None
    return url, web, gateway.notice


async def save_connection(
    request: Request,
    pool: Any,
    scope: Scope,
    body: ConnectionBody,
    *,
    agent_id: str | None = None,
) -> dict[str, Any]:
    """Test, then save, one connection (the workspace's, or one agent's)."""
    hub = hub_of(request)
    url, web_url, notice = await checked_urls(body)
    async with pool.connection() as conn:
        current = await hub.get(conn, scope.project, agent_id, exact=True)
        await _refuse_identity_change(conn, scope, agent_id, current, body.client_id, url)
    secret = body.client_secret
    if secret is None:
        if current is None:
            raise ApiError(
                422, "secret_required", "Enter the client secret.", field="client_secret"
            )
        if current.client_id != body.client_id:
            raise ApiError(
                422,
                "secret_required",
                "A different client ID needs its own secret. Paste it too.",
                field="client_secret",
            )
        if current.url != url:
            # Testing would send the stored secret to the new address.
            raise ApiError(
                422,
                "secret_required",
                "A different gateway URL needs the secret again. Paste it too.",
                field="client_secret",
            )
        secret = current.client_secret
    candidate = Connection(
        project=scope.project,
        url=url,
        client_id=body.client_id,
        client_secret=secret,
        web_url=web_url,
        version="candidate:" + _secrets.token_hex(8),
        agent_id=agent_id,
    )
    failure: ConduitUnavailable | None = None
    tools: list[dict[str, Any]] | None = None
    try:
        tools = await hub.offered_tools(candidate)
    except ConduitUnavailable as exc:
        failure = exc
        if not body.save_anyway:
            raise unavailable(exc, can_save_anyway=True, notice=notice) from None
    async with pool.connection() as conn, conn.transaction():
        # Again inside the save: a run may have been held since the first check.
        await _refuse_identity_change(conn, scope, agent_id, current, body.client_id, url)
        saved = await hub.put(
            conn,
            project=scope.project,
            agent_id=agent_id,
            user=scope.user,
            url=url,
            web_url=web_url,
            client_id=body.client_id,
            client_secret=body.client_secret,
        )
        if saved is None:  # deleted between the read and the save
            raise ApiError(
                422, "secret_required", "Enter the client secret.", field="client_secret"
            )
        await hub.record(conn, scope.project, agent_id, failure)
        detail: dict[str, Any] = {"url": url, "web_url": web_url, "client_id": body.client_id}
        if agent_id:
            detail["agent_id"] = agent_id
        if body.client_secret is None:
            detail["secret"] = "kept"
        if failure is not None:
            detail["saved_untested"] = failure.code
        await record(conn, scope, "conduit.set", target=agent_id or url, detail=detail)
        saved = await hub.describe(conn, scope.project, scope.user, agent_id)
    if failure is None:
        hub.client.adopt(candidate, saved["updated_at"].isoformat())
    return {**saved, "enabled": True, "tools": tools, "notice": notice}


async def _refuse_identity_change(
    conn: DbConn,
    scope: Scope,
    agent_id: str | None,
    current: Connection | None,
    client_id: str,
    url: str,
) -> None:
    """409 when the save changes which Conduit agent makes the calls while holds made
    by the current one are pending. An agent's first identity of its own counts: its
    holds so far went through the workspace connection."""
    if current is None:
        changes = agent_id is not None
    else:
        changes = current.client_id != client_id or current.url != url
    if not changes:
        return
    held = await holds.held_runs(conn, scope.project, agent_id)
    if held:
        runs = "1 run is" if held == 1 else f"{held} runs are"
        raise ApiError(
            409,
            "conduit_holds_pending",
            f"{runs} waiting on a Conduit decision made through the current connection."
            " Changing the client ID or gateway now would lose track of those calls. Let"
            " them finish or cancel them, then save again.",
            extra={"held_runs": held},
        )


async def test_saved(
    request: Request, pool: Any, scope: Scope, agent_id: str | None = None
) -> dict[str, Any]:
    hub = hub_of(request)
    async with pool.connection() as conn:
        try:
            connection = await hub.get(conn, scope.project, agent_id, exact=True)
        except ConduitUnavailable as exc:
            raise unavailable(exc) from None
    if connection is None:
        raise ApiError(404, "conduit_not_connected", "No Conduit connection to test.")
    try:
        tools = await hub.offered_tools(connection)
    except ConduitUnavailable as exc:
        async with pool.connection() as conn:
            await hub.record(conn, scope.project, agent_id, exc, version=connection.version)
        raise unavailable(exc) from None
    async with pool.connection() as conn:
        await hub.record(conn, scope.project, agent_id, None, version=connection.version)
        health = (await hub.describe(conn, scope.project, scope.user, agent_id)).get("health")
    return {"ok": True, "tools": tools, "health": health}


async def disconnect(
    request: Request, pool: Any, scope: Scope, agent_id: str | None = None
) -> dict[str, Any]:
    """Deletes a connection. Holds that used it end as `disconnected` (their runs resume
    with a tool error) and are withdrawn in Conduit with the credentials it had."""
    hub = hub_of(request)
    async with pool.connection() as conn:
        try:
            connection = await hub.get(conn, scope.project, agent_id, exact=True)
        except ConduitUnavailable:
            connection = None  # unreadable secret: delete anyway, nothing to withdraw with
    async with pool.connection() as conn, conn.transaction():
        released = await holds.release_on_disconnect(conn, scope.project, scope.user, agent_id)
        if not await hub.delete(conn, scope.project, agent_id):
            raise ApiError(404, "conduit_not_connected", "No Conduit connection")
        await record(
            conn,
            scope,
            "conduit.delete",
            target=agent_id,
            detail={
                "released_holds": len(released),
                **({"agent_id": agent_id} if agent_id else {}),
            },
        )
    if connection is not None and released:
        await holds.withdraw_released(pool, hub, connection, released)
    return {"released_holds": len(released)}


async def affected(conn: DbConn, project: str, agent_id: str | None = None) -> dict[str, Any]:
    """What disconnecting would touch: runs waiting on Conduit, and agents whose live
    version uses Conduit tools through this connection."""
    if agent_id is None:
        cur = await conn.execute(
            "SELECT a.name FROM agents a JOIN agent_versions v ON v.id = a.live_version_id"
            " WHERE a.project_id = %s AND EXISTS (SELECT 1 FROM unnest(v.tools) t"
            "  WHERE t LIKE 'conduit.%%')"
            " AND NOT EXISTS (SELECT 1 FROM conduit_connections c"
            "  WHERE c.project_id = a.project_id AND c.agent_id = a.id)"
            " ORDER BY a.name LIMIT 20",
            (project,),
        )
        agents = [r["name"] for r in await cur.fetchall()]
    else:
        agents = []
    return {"held_runs": await holds.held_runs(conn, project, agent_id), "agents": agents}


@router.get("/settings/conduit")
async def get_connection(request: Request, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    hub = request.app.state.models.conduit
    if hub is None:
        return {"connected": False, "enabled": False}
    async with pool.connection() as conn:
        described = await hub.describe(conn, scope.project, scope.user)
        if described["connected"]:
            described["affected"] = await affected(conn, scope.project)
        return {**described, "enabled": True}


@router.put("/settings/conduit")
async def put_connection(
    body: ConnectionBody, request: Request, scope: AdminScope, pool: Pool
) -> dict[str, Any]:
    _writer(scope)
    return await save_connection(request, pool, scope, body)


@router.delete("/settings/conduit")
async def delete_connection(request: Request, scope: AdminScope, pool: Pool) -> dict[str, Any]:
    _writer(scope)
    return await disconnect(request, pool, scope)


@router.post("/settings/conduit/test")
async def test_connection(request: Request, scope: AdminScope, pool: Pool) -> dict[str, Any]:
    """Fetches a token and lists the granted tools: proof the credentials work."""
    _writer(scope)
    return await test_saved(request, pool, scope)


@router.get("/settings/conduit/sample-check")
async def sample_check(request: Request, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    """Whether Conduit's sample documents are in this Conduit workspace: the Conduit
    sample agent's story needs the planted invoice to be searchable. One low-risk
    search through the workspace connection (it leaves an audit row in Conduit)."""
    hub = hub_of(request)
    connection = await hub.connection(pool, scope.project)
    if connection is None:
        raise ApiError(404, "conduit_not_connected", "Connect Conduit first.")
    documents_url = f"{connection.web_url}/app/documents" if connection.web_url else None
    try:
        out = await hub.client.call(
            connection,
            "search_documents",
            {"query": SAMPLE_QUERY},
            trace_id="tracebase-sample-check",
            risk="low",
            timeout=10,
        )
    except ConduitUnavailable as exc:
        raise unavailable(exc) from None
    if not out.ok:
        return {
            "ready": False,
            "reason": "search_refused",
            "message": "Conduit refused the search ("
            + str(out.result.get("error"))
            + "). Grant search_documents to this Conduit agent.",
            "documents_url": documents_url,
        }
    found = SAMPLE_QUERY in str(out.result)
    return {
        "ready": found,
        "reason": None if found else "sample_missing",
        "message": None
        if found
        else "Load Conduit's sample documents first: the sample ticket asks about invoice"
        " INV-5512, which is in them.",
        "documents_url": documents_url,
    }


@router.get("/tools")
async def list_tools(request: Request, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    """Every tool a version may list: Tracebase's own, then the Conduit agent's grants.
    With ?agent_id=, the Conduit tools of that agent's own connection, if it has one."""
    agent_id = request.query_params.get("agent_id") or None
    local = [
        {
            "name": name,
            "description": tool.spec.description,
            "risk": tool.risk,
            "source": "tracebase",
        }
        for name, tool in sorted(REGISTRY.items())
    ]
    conduit: dict[str, Any] = {
        "connected": False,
        "tools": [],
        "error": None,
        "web_url": None,
        "identity": None,
    }
    hub: ConduitHub | None = request.app.state.models.conduit
    if hub is not None:
        try:
            async with pool.connection() as conn:
                connection = await hub.get(conn, scope.project, agent_id)
                if connection is not None:
                    described = await hub.describe(
                        conn, scope.project, scope.user, connection.agent_id
                    )
                    conduit["health"] = described.get("health")
            if connection is not None:
                conduit.update(
                    connected=True,
                    web_url=connection.web_url,
                    identity="agent" if connection.agent_id else "workspace",
                )
                conduit["tools"] = [
                    {**t, "source": "conduit"} for t in await hub.offered_tools(connection)
                ]
        except ConduitUnavailable as exc:
            conduit["error"] = {"code": exc.code, "message": exc.message}
    return {"tools": local, "conduit": conduit}


async def snapshot(
    request: Request,
    pool: DbPool,
    project: str,
    tools: list[str],
    *,
    agent_id: str | None = None,
) -> dict[str, dict[str, Any]]:
    """The Conduit tool specs a new version freezes. 409 if any isn't granted now:
    `conduit_not_granted` with the missing tools and where to grant them.

    The connection row is read on a short-lived DB connection that is returned before
    Conduit is called, so a slow Conduit can't hold a pool connection."""
    wanted = [t for t in tools if is_conduit(t)]
    if not wanted:
        return {}
    hub = request.app.state.models.conduit
    if hub is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "conduit_disabled",
            "Conduit tools need TRACEBASE_SECRETS_KEY on this server.",
        )
    try:
        async with pool.connection() as conn:
            connection = await hub.get(conn, project, agent_id)
        if connection is None:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "conduit_not_connected",
                "Connect Conduit in Settings before using its tools.",
            )
        offered = {t["name"]: t for t in await hub.offered_tools(connection)}
    except ConduitUnavailable as exc:
        raise unavailable(exc) from None
    missing = sorted(set(wanted) - offered.keys())
    if missing:
        grants_url = f"{connection.web_url}/app/grants" if connection.web_url else None
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "conduit_not_granted",
            "Not granted to this project's Conduit agent: " + ", ".join(missing),
            extra={
                "missing": missing,
                "grants_url": grants_url,
                "client_id": connection.client_id,
            },
        )
    return {
        name: {k: offered[name][k] for k in ("description", "parameters", "risk")}
        for name in wanted
    }
