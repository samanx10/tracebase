"""Agents, their versions, and starting runs. Every query is scoped to the caller's project."""

import hashlib
import json
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Request, Response, status
from psycopg import errors
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator

from app import sample_agent
from app.conduit import VERSION_TOOL, is_conduit
from app.conduit.routes import snapshot
from app.config import get_settings
from app.db import DbConn, new_id, one
from app.deps import CurrentScope, Pool, Scope
from app.queue import enqueue
from app.runtime.providers import equivalent_names, parse_model_ref
from app.tools import REGISTRY

router = APIRouter(tags=["agents"])

AgentId = Annotated[str, Path(pattern=r"^agt_[0-9a-f]{12}$")]


class VersionFields(BaseModel):
    """What defines a version's behaviour. Changing any of it means a new version."""

    system_prompt: str = Field(min_length=1, max_length=20_000)
    # provider:model (anthropic:claude-sonnet-5-6, openai:gpt-5-mini, fake:triage), or a
    # legacy fake-*/gemini-* name. Stored exactly as given: versions are content-hashed.
    model: str = Field(min_length=3, max_length=160)
    tools: list[str] = Field(default_factory=list, max_length=10)
    max_steps: int = Field(default=6, ge=1, le=20)

    @field_validator("model")
    @classmethod
    def known_model(cls, model: str) -> str:
        parse_model_ref(model)  # ValueError names the problem; the provider is checked here.
        return model

    @field_validator("tools")
    @classmethod
    def known_tools(cls, tools: list[str]) -> list[str]:
        unknown = sorted(
            t for t in set(tools) - REGISTRY.keys() if not (is_conduit(t) and VERSION_TOOL.match(t))
        )
        if unknown:
            raise ValueError(f"unknown tools: {', '.join(unknown)}")
        return sorted(set(tools))


class AgentCreate(VersionFields):
    name: str = Field(min_length=1, max_length=80)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")


class RunCreate(BaseModel):
    ticket: str = Field(min_length=1, max_length=4000)


def content_hash(body: VersionFields, model: str | None = None) -> str:
    """Identity of a version's behaviour: two versions with the same hash behave the same."""
    canonical = json.dumps(
        [body.system_prompt, model or body.model, body.tools, body.max_steps],
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def equivalent_hashes(body: VersionFields) -> list[str]:
    """The hash under every spelling of the same model (fake-triage and fake:triage), so
    a resubmitted version is recognised whichever spelling either version used."""
    return sorted({content_hash(body, name) for name in equivalent_names(body.model)})


AGENT_SELECT = """
SELECT a.id, a.slug, a.name, a.created_at,
       v.id AS live_version_id, v.number AS live_version, v.model, v.tools, v.max_steps,
       (SELECT count(*) FROM runs r WHERE r.agent_id = a.id AND r.eval_id IS NULL) AS run_count,
       (SELECT max(r.created_at) FROM runs r
        WHERE r.agent_id = a.id AND r.eval_id IS NULL) AS last_run_at,
       (SELECT count(*) FROM eval_cases c WHERE c.agent_id = a.id) AS case_count
FROM agents a
LEFT JOIN agent_versions v ON v.id = a.live_version_id
"""


async def _get_agent(conn: DbConn, scope: Scope, agent_id: str) -> dict[str, Any] | None:
    cur = await conn.execute(
        AGENT_SELECT + " WHERE a.project_id = %s AND a.id = %s", (scope.project, agent_id)
    )
    return await cur.fetchone()


async def _require_agent(conn: DbConn, scope: Scope, agent_id: str) -> dict[str, Any]:
    """For an agent this request just created or found: a miss here is a bug, not a 404."""
    agent = await _get_agent(conn, scope, agent_id)
    if agent is None:
        raise LookupError(f"agent {agent_id} vanished mid-request")
    return agent


async def _create_agent(
    conn: DbConn,
    scope: Scope,
    body: AgentCreate,
    cases: list[dict[str, Any]] | None = None,
    tool_specs: dict[str, Any] | None = None,
) -> str:
    agent_id, version_id = new_id("agt"), new_id("ver")
    async with conn.transaction():
        # The live pointer FK is deferred, so the agent can point at v1 before v1 exists.
        await conn.execute(
            "INSERT INTO agents (id, project_id, slug, name, live_version_id, created_by)"
            " VALUES (%s, %s, %s, %s, %s, %s)",
            (agent_id, scope.project, body.slug, body.name, version_id, scope.user),
        )
        await conn.execute(
            "INSERT INTO agent_versions (id, agent_id, number, system_prompt, model, tools,"
            " max_steps, content_hash, created_by, tool_specs)"
            " VALUES (%s, %s, 1, %s, %s, %s, %s, %s, %s, %s)",
            (
                version_id,
                agent_id,
                body.system_prompt,
                body.model,
                body.tools,
                body.max_steps,
                content_hash(body),
                scope.user,
                Jsonb(tool_specs or {}),
            ),
        )
        for case in cases or []:
            await conn.execute(
                "INSERT INTO eval_cases (id, project_id, agent_id, name, input, expected,"
                " created_by) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    new_id("case"),
                    scope.project,
                    agent_id,
                    case["name"],
                    Jsonb(case["input"]),
                    Jsonb(case["expected"]),
                    scope.user,
                ),
            )
    return agent_id


@router.get("/agents")
async def list_agents(scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            AGENT_SELECT + " WHERE a.project_id = %s ORDER BY a.created_at", (scope.project,)
        )
        return {"agents": await cur.fetchall()}


@router.post("/agents", status_code=status.HTTP_201_CREATED)
async def create_agent(
    body: AgentCreate, request: Request, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    async with pool.connection() as conn:
        specs = await snapshot(request, conn, scope.project, body.tools)
        try:
            agent_id = await _create_agent(conn, scope, body, tool_specs=specs)
        except errors.UniqueViolation as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "An agent with this slug exists") from exc
        return await _require_agent(conn, scope, agent_id)


@router.post("/agents/sample", status_code=status.HTTP_201_CREATED)
async def load_sample_agent(scope: CurrentScope, pool: Pool, response: Response) -> dict[str, Any]:
    """Idempotent: a second click returns the existing sample agent with 200."""
    body = AgentCreate(
        name=sample_agent.NAME,
        slug=sample_agent.SLUG,
        system_prompt=sample_agent.SYSTEM_PROMPT,
        model=get_settings().sample_agent_model,
        tools=sample_agent.TOOLS,
        max_steps=sample_agent.MAX_STEPS,
    )
    async with pool.connection() as conn:
        try:
            agent_id = await _create_agent(conn, scope, body, sample_agent.SAMPLE_CASES)
        except errors.UniqueViolation:
            cur = await conn.execute(
                "SELECT id FROM agents WHERE project_id = %s AND slug = %s",
                (scope.project, sample_agent.SLUG),
            )
            agent_id = (await one(cur))["id"]
            response.status_code = status.HTTP_200_OK
        agent = await _require_agent(conn, scope, agent_id)
    return {**agent, "sample_ticket": sample_agent.SAMPLE_TICKET}


@router.post("/agents/sample/conduit", status_code=status.HTTP_201_CREATED)
async def load_conduit_sample_agent(
    request: Request, scope: CurrentScope, pool: Pool, response: Response
) -> dict[str, Any]:
    """Idempotent. Needs this project's Conduit agent to be granted the sample's tools."""
    body = AgentCreate(
        name=sample_agent.CONDUIT_NAME,
        slug=sample_agent.CONDUIT_SLUG,
        system_prompt=sample_agent.CONDUIT_SYSTEM_PROMPT,
        model=get_settings().sample_agent_model,
        tools=sample_agent.CONDUIT_TOOLS,
        max_steps=sample_agent.MAX_STEPS,
    )
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT id FROM agents WHERE project_id = %s AND slug = %s",
            (scope.project, sample_agent.CONDUIT_SLUG),
        )
        existing = await cur.fetchone()
        if existing:
            response.status_code = status.HTTP_200_OK
            agent_id = existing["id"]
        else:
            specs = await snapshot(request, conn, scope.project, body.tools)
            try:
                agent_id = await _create_agent(conn, scope, body, tool_specs=specs)
            except errors.UniqueViolation:
                raise HTTPException(status.HTTP_409_CONFLICT, "Created concurrently") from None
        agent = await _require_agent(conn, scope, agent_id)
    return {**agent, "sample_ticket": sample_agent.CONDUIT_SAMPLE_TICKET}


async def rollback_target(
    conn: DbConn, agent_id: str, live_id: str | None
) -> dict[str, Any] | None:
    cur = await conn.execute(
        "SELECT v.id, v.number FROM promotions p JOIN agent_versions v ON v.id=p.from_version_id"
        " WHERE p.agent_id=%s AND p.kind='promote' AND p.to_version_id=%s"
        " ORDER BY p.created_at DESC LIMIT 1",
        (agent_id, live_id),
    )
    return await cur.fetchone()


@router.get("/agents/{agent_id}")
async def get_agent(agent_id: AgentId, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        agent = await _get_agent(conn, scope, agent_id)
        if agent is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
        cur = await conn.execute(
            "SELECT id, number, model, tools, max_steps, content_hash, system_prompt, created_at,"
            " id = %s AS is_live FROM agent_versions WHERE agent_id = %s ORDER BY number DESC",
            (agent["live_version_id"], agent_id),
        )
        versions = await cur.fetchall()
        target = await rollback_target(conn, agent_id, agent["live_version_id"])
        return {
            **agent,
            "versions": versions,
            "rollback_version": target["number"] if target else None,
        }


@router.post("/agents/{agent_id}/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_run(
    agent_id: AgentId, body: RunCreate, scope: CurrentScope, pool: Pool
) -> dict[str, str]:
    run_id = new_id("run")
    # One transaction: the run and the job that executes it exist together or not at all.
    async with pool.connection() as conn, conn.transaction():
        agent = await _get_agent(conn, scope, agent_id)
        if agent is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
        if agent["live_version_id"] is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Agent has no live version")
        if scope.is_demo:
            # Serialize the count and insert even across different agents.
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (scope.user,)
            )
            limit = get_settings().demo_run_limit
            cur = await conn.execute(
                "SELECT count(*) AS n FROM runs WHERE created_by = %s AND eval_id IS NULL",
                (scope.user,),
            )
            if (await one(cur))["n"] >= limit:
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    f"Demo sessions are limited to {limit} runs. Sign in to keep going.",
                )
        await conn.execute(
            "INSERT INTO runs (id, project_id, agent_id, version_id, input, created_by)"
            " VALUES (%s, %s, %s, %s, %s, %s)",
            (
                run_id,
                scope.project,
                agent_id,
                agent["live_version_id"],
                Jsonb(body.model_dump()),
                scope.user,
            ),
        )
        await enqueue(conn, is_demo=scope.is_demo, run_id=run_id)
    return {"id": run_id, "status": "queued"}
