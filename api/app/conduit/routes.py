"""Connect a project to Conduit, test the connection, and list the tools a version may use.

The connection is workspace-wide: a Conduit agent is a service identity, not a
person. The client secret is write-only (responses carry its last four characters)
and sealed like model keys. Demo sessions can read but not write.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator

from app.conduit import ConduitHub, ConduitUnavailable, is_conduit
from app.config import get_settings
from app.db import DbConn
from app.deps import CurrentScope, Pool
from app.model_keys import ApiError, _check_base_url, _writer
from app.tools import REGISTRY

router = APIRouter(tags=["conduit"])


class ConnectionBody(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    web_url: str | None = Field(default=None, max_length=500)
    client_id: str = Field(min_length=1, max_length=200)
    client_secret: str = Field(min_length=8, max_length=1000)

    @field_validator("client_id", "client_secret")
    @classmethod
    def single_token(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ch.isspace() for ch in value):
            raise ValueError("must be a single token without spaces")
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


def _unavailable(exc: ConduitUnavailable) -> ApiError:
    code = status.HTTP_502_BAD_GATEWAY
    if exc.code == "conduit_auth_failed":
        code = 422
    return ApiError(code, exc.code, exc.message)


async def _url(url: str) -> str:
    return await _check_base_url(url, allow_private=get_settings().conduit_url_allow_private)


@router.get("/settings/conduit")
async def get_connection(request: Request, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    hub = request.app.state.models.conduit
    if hub is None:
        return {"connected": False, "enabled": False}
    async with pool.connection() as conn:
        return {**await hub.describe(conn, scope.project, scope.user), "enabled": True}


@router.put("/settings/conduit")
async def put_connection(
    body: ConnectionBody, request: Request, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    _writer(scope)
    hub = hub_of(request)
    url = await _url(body.url)
    # Links only (never called by the server), so any http(s) origin is fine.
    web_url = body.web_url.strip().rstrip("/") if body.web_url and body.web_url.strip() else None
    if web_url and not web_url.startswith(("http://", "https://")):
        raise ApiError(422, "invalid_web_url", "web_url must be an http(s) URL.")
    async with pool.connection() as conn:
        saved = await hub.put(
            conn,
            project=scope.project,
            user=scope.user,
            url=url,
            web_url=web_url,
            client_id=body.client_id,
            client_secret=body.client_secret,
        )
    return {**saved, "enabled": True}


@router.delete("/settings/conduit", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(request: Request, scope: CurrentScope, pool: Pool) -> Response:
    _writer(scope)
    hub = hub_of(request)
    async with pool.connection() as conn:
        if not await hub.delete(conn, scope.project):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No Conduit connection")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/settings/conduit/test")
async def test_connection(request: Request, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    """Fetches a token and lists the granted tools: proof the credentials work."""
    _writer(scope)
    hub = hub_of(request)
    try:
        connection = await hub.connection(pool, scope.project)
        if connection is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No Conduit connection")
        tools = await hub.offered_tools(connection)
    except ConduitUnavailable as exc:
        raise _unavailable(exc) from None
    return {"ok": True, "tools": tools}


@router.get("/tools")
async def list_tools(request: Request, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    """Every tool a version may list: Tracebase's own, then the Conduit agent's grants."""
    local = [
        {
            "name": name,
            "description": tool.spec.description,
            "risk": tool.risk,
            "source": "tracebase",
        }
        for name, tool in sorted(REGISTRY.items())
    ]
    conduit: dict[str, Any] = {"connected": False, "tools": [], "error": None, "web_url": None}
    hub: ConduitHub | None = request.app.state.models.conduit
    if hub is not None:
        try:
            connection = await hub.connection(pool, scope.project)
            if connection is not None:
                conduit.update(connected=True, web_url=connection.web_url)
                conduit["tools"] = [
                    {**t, "source": "conduit"} for t in await hub.offered_tools(connection)
                ]
        except ConduitUnavailable as exc:
            conduit["error"] = {"code": exc.code, "message": exc.message}
    return {"tools": local, "conduit": conduit}


async def snapshot(
    request: Request, conn: DbConn, project: str, tools: list[str]
) -> dict[str, dict[str, Any]]:
    """The Conduit tool specs a new version freezes. 409 if any isn't granted now."""
    wanted = [t for t in tools if is_conduit(t)]
    if not wanted:
        return {}
    hub = request.app.state.models.conduit
    if hub is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Conduit tools need TRACEBASE_SECRETS_KEY on this server."
        )
    try:
        connection = await hub.get(conn, project)
        if connection is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Connect Conduit in Settings before using its tools."
            )
        offered = {t["name"]: t for t in await hub.offered_tools(connection)}
    except ConduitUnavailable as exc:
        raise _unavailable(exc) from None
    missing = sorted(set(wanted) - offered.keys())
    if missing:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Not granted to this project's Conduit agent: " + ", ".join(missing),
        )
    return {
        name: {k: offered[name][k] for k in ("description", "parameters", "risk")}
        for name in wanted
    }
