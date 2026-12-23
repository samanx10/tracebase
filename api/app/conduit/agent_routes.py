"""Conduit per agent and per run.

    GET    /agents/{id}/conduit                 the agent's effective Conduit identity
    PUT    /agents/{id}/conduit                 give the agent its own Conduit agent
    DELETE /agents/{id}/conduit                 back to the workspace connection
    POST   /agents/{id}/conduit/test            test the agent's own connection
    GET    /agents/{id}/conduit/drift           live version's Conduit tool specs vs now
    POST   /agents/{id}/conduit/refresh-specs   new version with today's specs (not live)
    POST   /runs/{id}/conduit/refresh           someone is watching: poll the hold now

Least privilege (XDX-15): each Tracebase agent can call Conduit as its own Conduit
agent, granted only what it needs. Without one it uses the workspace connection.
Managing identities is for admins, like the workspace connection.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Path, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError

from app.agents import OutputSchema, VersionFields, content_hash, equivalent_hashes
from app.conduit import ConduitHub, ConduitUnavailable, holds, is_conduit
from app.conduit.routes import (
    ConnectionBody,
    disconnect,
    hub_of,
    save_connection,
    test_saved,
    unavailable,
)
from app.db import DbConn, new_id
from app.deps import AdminScope, CurrentScope, MemberScope, Pool, Scope
from app.errors import ApiError
from app.model_keys import _writer

router = APIRouter(tags=["conduit"])

AgentId = Annotated[str, Path(pattern=r"^agt_[0-9a-f]{12}$")]
RunId = Annotated[str, Path(pattern=r"^run_[0-9a-f]{12}$")]
SPEC_KEYS = ("description", "parameters", "risk")


async def _agent(conn: DbConn, scope: Scope, agent_id: str) -> dict[str, Any]:
    cur = await conn.execute(
        "SELECT a.id, a.name, a.live_version_id, v.number AS live_version, v.tools,"
        " v.tool_specs FROM agents a LEFT JOIN agent_versions v ON v.id = a.live_version_id"
        " WHERE a.project_id = %s AND a.id = %s",
        (scope.project, agent_id),
    )
    agent = await cur.fetchone()
    if agent is None:
        raise ApiError(404, "not_found", "Agent not found")
    return agent


@router.get("/agents/{agent_id}/conduit")
async def get_agent_conduit(
    agent_id: AgentId, request: Request, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    hub: ConduitHub | None = request.app.state.models.conduit
    async with pool.connection() as conn:
        agent = await _agent(conn, scope, agent_id)
        if hub is None:
            return {"enabled": False, "effective": "none", "own": {"connected": False}}
        own = await hub.describe(conn, scope.project, scope.user, agent_id)
        workspace = await hub.describe(conn, scope.project, scope.user)
        held = await holds.held_runs(conn, scope.project, agent_id) if own["connected"] else 0
    effective = "agent" if own["connected"] else "workspace" if workspace["connected"] else "none"
    uses = any(is_conduit(t) for t in agent["tools"] or [])
    return {
        "enabled": True,
        "effective": effective,
        "uses_conduit": uses,
        "own": {**own, "held_runs": held} if own["connected"] else own,
        "workspace": workspace,
    }


@router.put("/agents/{agent_id}/conduit")
async def put_agent_conduit(
    agent_id: AgentId, body: ConnectionBody, request: Request, scope: AdminScope, pool: Pool
) -> dict[str, Any]:
    _writer(scope)
    async with pool.connection() as conn:
        await _agent(conn, scope, agent_id)
    return await save_connection(request, pool, scope, body, agent_id=agent_id)


@router.delete("/agents/{agent_id}/conduit")
async def delete_agent_conduit(
    agent_id: AgentId, request: Request, scope: AdminScope, pool: Pool
) -> dict[str, Any]:
    _writer(scope)
    async with pool.connection() as conn:
        await _agent(conn, scope, agent_id)
    return await disconnect(request, pool, scope, agent_id)


@router.post("/agents/{agent_id}/conduit/test")
async def test_agent_conduit(
    agent_id: AgentId, request: Request, scope: AdminScope, pool: Pool
) -> dict[str, Any]:
    _writer(scope)
    async with pool.connection() as conn:
        await _agent(conn, scope, agent_id)
    return await test_saved(request, pool, scope, agent_id)


async def _drift(
    request: Request, conn: DbConn, scope: Scope, agent: dict[str, Any]
) -> dict[str, Any]:
    """The live version's frozen Conduit specs against what the agent is granted now."""
    frozen: dict[str, Any] = agent["tool_specs"] or {}
    wanted = [t for t in agent["tools"] or [] if is_conduit(t)]
    if not wanted:
        return {"uses_conduit": False, "changed": False, "tools": []}
    hub = hub_of(request)
    connection = await hub.get(conn, scope.project, agent["id"])
    if connection is None:
        raise ApiError(409, "conduit_not_connected", "Connect Conduit in Settings first.")
    try:
        offered = {t["name"]: t for t in await hub.offered_tools(connection)}
    except ConduitUnavailable as exc:
        raise unavailable(exc) from None
    tools = []
    for name in wanted:
        now = offered.get(name)
        then = frozen.get(name)
        fields: list[str] = []
        if now is None:
            change = "not_granted"
        elif then is None:
            change = "added"
        else:
            fields = [k for k in SPEC_KEYS if then.get(k) != now.get(k)]
            change = "changed" if fields else "same"
        entry: dict[str, Any] = {"name": name, "change": change}
        if change == "changed":
            entry["fields"] = fields
        tools.append(entry)
    return {
        "uses_conduit": True,
        "live_version": agent["live_version"],
        "changed": any(t["change"] != "same" for t in tools),
        "refreshable": all(t["change"] != "not_granted" for t in tools),
        "tools": tools,
        "specs": {n: {k: offered[n][k] for k in SPEC_KEYS} for n in wanted if n in offered},
    }


@router.get("/agents/{agent_id}/conduit/drift")
async def conduit_drift(
    agent_id: AgentId, request: Request, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    async with pool.connection() as conn:
        agent = await _agent(conn, scope, agent_id)
        out = await _drift(request, conn, scope, agent)
    out.pop("specs", None)
    return out


@router.post("/agents/{agent_id}/conduit/refresh-specs", status_code=201)
async def refresh_specs(
    agent_id: AgentId, request: Request, scope: MemberScope, pool: Pool
) -> dict[str, Any]:
    """A new version identical to the live one (prompt, model, tools, steps and output
    contract) but with the Conduit tool specs as they are now, based on the live one.
    It doesn't serve until it is evaluated and promoted, like any version."""
    async with pool.connection() as conn:
        agent = await _agent(conn, scope, agent_id)
        drift = await _drift(request, conn, scope, agent)
    if not drift["uses_conduit"]:
        raise ApiError(409, "no_conduit_tools", "The live version uses no Conduit tools.")
    if not drift["changed"]:
        raise ApiError(409, "conduit_specs_current", "The Conduit tools haven't changed.")
    if not drift["refreshable"]:
        missing = [t["name"] for t in drift["tools"] if t["change"] == "not_granted"]
        raise ApiError(
            409,
            "conduit_not_granted",
            "Not granted to this agent's Conduit identity any more: " + ", ".join(missing),
            extra={"missing": missing},
        )
    specs = drift["specs"]
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "SELECT a.id, v.id AS version_id, v.system_prompt, v.model, v.tools, v.max_steps,"
            " v.output_schema FROM agents a"
            " JOIN agent_versions v ON v.id = a.live_version_id"
            " WHERE a.project_id = %s AND a.id = %s FOR UPDATE OF a",
            (scope.project, agent_id),
        )
        live = await cur.fetchone()
        if live is None:
            raise ApiError(404, "not_found", "Agent not found")
        try:
            contract = (
                None
                if live["output_schema"] is None
                else OutputSchema.model_validate(live["output_schema"])
            )
        except ValidationError:
            raise ApiError(
                409,
                "output_schema_unsupported",
                "The live version's output contract can't be saved again as it is. Create"
                " the new version from the editor instead.",
            ) from None
        body = VersionFields(
            system_prompt=live["system_prompt"],
            model=live["model"],
            tools=live["tools"],
            max_steps=live["max_steps"],
            output_schema=contract,
        )
        digest = content_hash(body, tool_specs=specs)
        cur = await conn.execute(
            "SELECT number FROM agent_versions WHERE agent_id = %s"
            " AND content_hash = ANY(%s) AND tool_specs = %s ORDER BY number LIMIT 1",
            (agent_id, equivalent_hashes(body, specs), Jsonb(specs)),
        )
        same = await cur.fetchone()
        if same:
            raise ApiError(
                409,
                "version_exists",
                f"v{same['number']} already has these Conduit tools. Evaluate and promote it.",
            )
        cur = await conn.execute(
            "INSERT INTO agent_versions (id, agent_id, number, system_prompt, model, tools,"
            " max_steps, content_hash, created_by, tool_specs, output_schema, base_version_id)"
            " SELECT %s, %s, coalesce(max(number), 0) + 1, %s, %s, %s, %s, %s, %s, %s, %s, %s"
            " FROM agent_versions WHERE agent_id = %s"
            " RETURNING id, number, model, tools, max_steps, content_hash, created_at,"
            " output_schema",
            (
                new_id("ver"),
                agent_id,
                body.system_prompt,
                body.model,
                body.tools,
                body.max_steps,
                digest,
                scope.user,
                Jsonb(specs),
                None if (stored := body.contract()) is None else Jsonb(stored),
                live["version_id"],
                agent_id,
            ),
        )
        version = await cur.fetchone()
    return {"version": version, "refreshed_from": drift["live_version"]}


class RefreshBody(BaseModel):
    # False: only "someone is watching" (a heartbeat). True: also ask Conduit now.
    poll: bool = True


@router.post("/runs/{run_id}/conduit/refresh")
async def refresh_run(
    run_id: RunId,
    request: Request,
    scope: CurrentScope,
    pool: Pool,
    body: RefreshBody | None = None,
) -> dict[str, Any]:
    """Called by the run page when it becomes visible, every few seconds while it stays
    open (poll=false), and by "Check Conduit now". 404 for another project's run."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT 1 FROM runs WHERE id = %s AND project_id = %s", (run_id, scope.project)
        )
        if await cur.fetchone() is None:
            raise ApiError(404, "not_found", "Run not found")
    hub: ConduitHub | None = request.app.state.models.conduit
    if hub is None:
        return {"held": False, "polled": False, "decision": None, "run_status": None}
    return await holds.refresh(pool, hub, run_id, scope.project, poll=body.poll if body else True)
