"""Agents, their versions, and starting runs. Every query is scoped to the caller's project."""

import hashlib
import json
import re
from typing import Annotated, Any, Literal, LiteralString

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response, status
from psycopg import errors
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from app import run_guards, sample_agent, templates
from app.conduit import VERSION_TOOL, is_conduit, spec_hash
from app.conduit.routes import snapshot
from app.config import get_settings
from app.db import DbConn, new_id, one
from app.deps import CurrentScope, Pool, Scope
from app.errors import ApiError
from app.queue import enqueue
from app.release_access import ensure_can_promote
from app.runtime.output import check_schema
from app.runtime.providers import equivalent_names, parse_model_ref
from app.tools import REGISTRY

router = APIRouter(tags=["agents"])

AgentId = Annotated[str, Path(pattern=r"^agt_[0-9a-f]{12}$")]
VersionId = Annotated[str, Field(pattern=r"^ver_[0-9a-f]{12}$")]
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")

# Run input bounds. A ticket keeps its original limit; free text and objects get more room
# (an invoice or a document excerpt is longer than a support ticket).
MAX_TICKET = 4000
MAX_INPUT_TEXT = 20_000
MAX_INPUT_JSON = 16_384


class OutputSchema(BaseModel):
    """A version's output contract (K5). `triage` is the default and is stored as NULL."""

    preset: Literal["triage", "text", "json"]
    schema_: dict[str, Any] | None = Field(default=None, alias="schema")

    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def schema_fits_preset(self):
        if self.schema_ is not None:
            if self.preset != "json":
                raise ValueError("only the json preset takes a schema")
            check_schema(self.schema_)
        return self

    def stored(self) -> dict[str, Any] | None:
        if self.preset == "triage":
            return None
        if self.preset == "json" and self.schema_ is not None:
            return {"preset": "json", "schema": self.schema_}
        return {"preset": self.preset}


def _known_model(model: str) -> str:
    parse_model_ref(model)  # ValueError names the problem; the provider is checked here.
    return model


def _known_tools(tools: list[str]) -> list[str]:
    unknown = sorted(
        t for t in set(tools) - REGISTRY.keys() if not (is_conduit(t) and VERSION_TOOL.match(t))
    )
    if unknown:
        raise ValueError(f"unknown tools: {', '.join(unknown)}")
    return sorted(set(tools))


class VersionFields(BaseModel):
    """What defines a version's behaviour. Changing any of it means a new version."""

    system_prompt: str = Field(min_length=1, max_length=20_000)
    # provider:model (anthropic:claude-sonnet-5-6, openai:gpt-5-mini, fake:triage), or a
    # legacy fake-*/gemini-* name. Stored exactly as given: versions are content-hashed.
    model: str = Field(min_length=3, max_length=160)
    tools: list[str] = Field(default_factory=list, max_length=10)
    max_steps: int = Field(default=6, ge=1, le=20)
    # Absent (or the triage preset) is the triage contract every older version has.
    output_schema: OutputSchema | None = None

    @field_validator("model")
    @classmethod
    def known_model(cls, model: str) -> str:
        return _known_model(model)

    @field_validator("tools")
    @classmethod
    def known_tools(cls, tools: list[str]) -> list[str]:
        return _known_tools(tools)

    def contract(self) -> dict[str, Any] | None:
        return self.output_schema.stored() if self.output_schema else None


class VersionCreate(VersionFields):
    # The version this one was edited from ("Based on v3"). Not part of the hash.
    base_version_id: VersionId | None = None


SampleInput = Annotated[str | dict[str, Any], Field()]


def check_input(value: str | dict[str, Any], *, ticket: bool = False) -> str | dict[str, Any]:
    if isinstance(value, str):
        limit = MAX_TICKET if ticket else MAX_INPUT_TEXT
        if not value.strip():
            raise ValueError("input can't be empty")
        if len(value) > limit:
            raise ValueError(f"input must be at most {limit:,} characters")
        return value
    if not value:
        raise ValueError("input object can't be empty")
    if len(json.dumps(value, separators=(",", ":"))) > MAX_INPUT_JSON:
        raise ValueError(f"input object must be at most {MAX_INPUT_JSON:,} bytes as JSON")
    return value


class ReleasePolicy(BaseModel):
    """How strict the gate is for one agent. Copied into each eval when it starts."""

    trials: Literal[1, 3, 5] = 3
    tolerance: float = Field(default=0.0, ge=0.0, le=0.5)
    # 0.15 = the candidate may cost 15% more per run than live. null: no limit.
    # Left out: the server default (GATE_MAX_COST_INCREASE).
    max_cost_increase: float | None = Field(default=None, ge=0.0, le=10.0)

    @field_validator("max_cost_increase")
    @classmethod
    def four_places(cls, value: float | None) -> float | None:
        # As stored on the eval, so the two compare equal.
        return None if value is None else round(value, 4)

    def stored(self) -> dict[str, Any]:
        """The policy as saved. "No limit" (null) and "not set" stay different."""
        unset = {"max_cost_increase"} - self.model_fields_set
        return self.model_dump(exclude=unset)


class AgentCreate(BaseModel):
    """A new agent and its first version. With `template`, every version field left out
    comes from the template (app/templates.py)."""

    name: str = Field(min_length=1, max_length=80)
    # Left out: made from the name, with -2, -3... when taken.
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    template: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    system_prompt: str | None = Field(default=None, min_length=1, max_length=20_000)
    model: str | None = Field(default=None, min_length=3, max_length=160)
    tools: list[str] | None = Field(default=None, max_length=10)
    max_steps: int | None = Field(default=None, ge=1, le=20)
    output_schema: OutputSchema | None = None
    sample_input: SampleInput | None = None
    # Add the template's starter cases (ignored without a template).
    starter_cases: bool = True

    @field_validator("sample_input")
    @classmethod
    def sample_fits(cls, value: str | dict[str, Any] | None) -> str | dict[str, Any] | None:
        return None if value is None else check_input(value)

    @field_validator("model")
    @classmethod
    def known_model(cls, model: str | None) -> str | None:
        return None if model is None else _known_model(model)

    @field_validator("tools")
    @classmethod
    def known_tools(cls, tools: list[str] | None) -> list[str] | None:
        return None if tools is None else _known_tools(tools)

    def resolve(self) -> tuple[VersionFields, templates.Template | None]:
        """The first version's fields: the body's, falling back to the template's."""
        template = None
        if self.template is not None:
            try:
                template = templates.get(self.template)
            except ValueError as exc:
                raise ApiError(422, "unknown_template", str(exc)) from None
        fields: dict[str, Any] = {
            "system_prompt": self.system_prompt,
            "model": self.model,
            "tools": self.tools,
            "max_steps": self.max_steps,
            "output_schema": self.output_schema,
        }
        if template is not None:
            fields = {
                "system_prompt": self.system_prompt or template.system_prompt,
                "model": self.model or template.fake_model,
                "tools": list(template.tools) if self.tools is None else self.tools,
                "max_steps": self.max_steps or template.max_steps,
                "output_schema": self.output_schema
                or (
                    OutputSchema.model_validate(template.output_schema)
                    if template.output_schema
                    else None
                ),
            }
        missing = [k for k in ("system_prompt", "model") if not fields[k]]
        if missing:
            raise ApiError(
                422, "missing_fields", f"Give {' and '.join(missing)}, or choose a template."
            )
        try:
            version = VersionFields.model_validate(
                {k: v for k, v in fields.items() if v is not None}
            )
        except ValidationError as exc:
            problem = exc.errors()[0]
            where = ".".join(str(p) for p in problem["loc"])
            raise ApiError(422, "invalid_version", f"{where}: {problem['msg']}") from None
        return version, template


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    # null clears it.
    sample_input: SampleInput | None = None
    release_policy: ReleasePolicy | None = None
    archived: bool | None = None

    @field_validator("sample_input")
    @classmethod
    def sample_fits(cls, value: str | dict[str, Any] | None) -> str | dict[str, Any] | None:
        return None if value is None else check_input(value)


class RunCreate(BaseModel):
    """`input` is text or a JSON object. `ticket` is the original name for text input."""

    input: str | dict[str, Any] | None = None
    ticket: str | None = None
    # Try a saved version that isn't live. Such a run is a playground run: not traffic.
    version_id: VersionId | None = None

    @model_validator(mode="after")
    def one_input(self):
        if (self.input is None) == (self.ticket is None):
            raise ValueError("send input (or its alias ticket), not both")
        if self.ticket is not None:
            check_input(self.ticket, ticket=True)
        else:
            assert self.input is not None
            check_input(self.input)
        return self

    def value(self) -> str | dict[str, Any]:
        value = self.input if self.ticket is None else self.ticket
        assert value is not None
        return value


def stored_input(
    value: str | dict[str, Any], contract: dict[str, Any] | None, *, ticket: bool = False
) -> dict[str, Any]:
    """How a run's input is stored (K5). Text for a triage agent keeps the original
    `{"ticket": ...}` form, so its prompt, replay and eval cache are what they were.
    Everything else is `{"input": ...}`."""
    if isinstance(value, str) and (ticket or contract is None):
        return {"ticket": value}
    return {"input": value}


def input_value(stored: dict[str, Any]) -> str | dict[str, Any]:
    """The text or object a stored input holds."""
    if "input" in stored:
        return stored["input"]
    if "ticket" in stored:
        return stored["ticket"]
    return stored


def input_text(stored: dict[str, Any]) -> str:
    value = input_value(stored)
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def content_hash(
    body: VersionFields,
    model: str | None = None,
    *,
    tool_specs: dict[str, Any] | None = None,
) -> str:
    """Identity of a version's behaviour: two versions with the same hash behave the same.

    A version with an output contract hashes it too, and so do the Conduit tool specs it
    froze (TPR-07: a changed Conduit schema behaves differently). A triage version
    without Conduit tools hashes exactly as before either existed, so every saved
    version keeps its hash.
    """
    parts: list[Any] = [body.system_prompt, model or body.model, body.tools, body.max_steps]
    contract = body.contract()
    if contract is not None:
        parts.append(contract)
    specs = spec_hash(tool_specs)
    if specs:
        parts.append({"conduit_specs": specs})
    canonical = json.dumps(parts, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def equivalent_hashes(body: VersionFields, tool_specs: dict[str, Any] | None = None) -> list[str]:
    """The hash under every spelling of the same model (fake-triage and fake:triage), so
    a resubmitted version is recognised whichever spelling either version used. Also the
    hash without Conduit specs, which versions saved before W9 carry: compare tool_specs
    as well when matching on these."""
    names = equivalent_names(body.model)
    hashes = {content_hash(body, name, tool_specs=tool_specs) for name in names}
    hashes |= {content_hash(body, name) for name in names}
    return sorted(hashes)


# Per-agent counts come from a LATERAL join each, so a project with many agents costs
# one index scan per agent instead of one correlated subquery per column.
AGENT_SELECT = """
SELECT a.id, a.slug, a.name, a.created_at, a.archived_at, a.sample_input, a.release_policy,
       a.template,
       v.id AS live_version_id, v.number AS live_version, v.model, v.tools, v.max_steps,
       v.output_schema,
       coalesce(rs.run_count, 0) AS run_count, rs.last_run_at,
       coalesce(cs.case_count, 0) AS case_count
FROM agents a
LEFT JOIN agent_versions v ON v.id = a.live_version_id
LEFT JOIN LATERAL (
    SELECT count(*) AS run_count, max(r.created_at) AS last_run_at FROM runs r
    WHERE r.agent_id = a.id AND r.eval_id IS NULL AND NOT r.playground
) rs ON true
LEFT JOIN LATERAL (
    SELECT count(*) AS case_count FROM eval_cases c WHERE c.agent_id = a.id
) cs ON true
"""


def _present(agent: dict[str, Any]) -> dict[str, Any]:
    """What the API shows of an agent row: its output preset and run-form examples."""
    contract = agent.get("output_schema")
    agent["output_preset"] = (contract or {}).get("preset", "triage")
    agent["examples"] = [
        {"label": label, "input": text} for label, text in templates.examples_for(agent)
    ]
    if agent.get("sample_input") is None:
        agent["sample_input"] = templates.default_sample(agent)
    return agent


async def _get_agent(conn: DbConn, scope: Scope, agent_id: str) -> dict[str, Any] | None:
    cur = await conn.execute(
        AGENT_SELECT + " WHERE a.project_id = %s AND a.id = %s", (scope.project, agent_id)
    )
    agent = await cur.fetchone()
    return _present(agent) if agent else None


async def _require_agent(conn: DbConn, scope: Scope, agent_id: str) -> dict[str, Any]:
    """For an agent this request just created or found: a miss here is a bug, not a 404."""
    agent = await _get_agent(conn, scope, agent_id)
    if agent is None:
        raise LookupError(f"agent {agent_id} vanished mid-request")
    return agent


def archived_error() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "agent_archived",
        "This agent is archived. Restore it on its page to run or change it.",
    )


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:56].strip("-")
    return slug or "agent"


async def _free_slug(conn: DbConn, project: str, base: str) -> str:
    """`base`, or `base-N` with the lowest N not taken in this project."""
    cur = await conn.execute(
        "SELECT slug FROM agents WHERE project_id = %s AND (slug = %s OR slug LIKE %s)",
        (project, base, base + "-%"),
    )
    taken = {row["slug"] for row in await cur.fetchall()}
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


async def _create_agent(
    conn: DbConn,
    scope: Scope,
    *,
    name: str,
    slug: str | None,
    version: VersionFields,
    cases: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
    tool_specs: dict[str, Any] | None = None,
    sample_input: str | dict[str, Any] | None = None,
    template: str | None = None,
) -> str:
    """Inserts the agent, v1 and any seed cases. With `slug` None, picks a free one from
    the name (retrying if someone takes it meanwhile). An explicit slug that is taken
    raises UniqueViolation."""
    auto = slug is None
    for _attempt in range(5):
        agent_id, version_id = new_id("agt"), new_id("ver")
        chosen = await _free_slug(conn, scope.project, slugify(name)) if auto else slug
        try:
            async with conn.transaction():
                # The live pointer FK is deferred, so the agent can point at v1 before it exists.
                await conn.execute(
                    "INSERT INTO agents (id, project_id, slug, name, live_version_id, created_by,"
                    " sample_input, template) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        agent_id,
                        scope.project,
                        chosen,
                        name,
                        version_id,
                        scope.user,
                        None if sample_input is None else Jsonb(sample_input),
                        template,
                    ),
                )
                await conn.execute(
                    "INSERT INTO agent_versions (id, agent_id, number, system_prompt, model,"
                    " tools, max_steps, content_hash, created_by, tool_specs, output_schema)"
                    " VALUES (%s, %s, 1, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        version_id,
                        agent_id,
                        version.system_prompt,
                        version.model,
                        version.tools,
                        version.max_steps,
                        content_hash(version, tool_specs=tool_specs),
                        scope.user,
                        Jsonb(tool_specs or {}),
                        _jsonb(version.contract()),
                    ),
                )
                for case in cases or []:
                    await conn.execute(
                        "INSERT INTO eval_cases (id, project_id, agent_id, name, input, expected,"
                        " created_by, source) VALUES (%s, %s, %s, %s, %s, %s, %s, 'seed')",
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
        except errors.UniqueViolation:
            if not auto:
                raise
    raise ApiError(409, "slug_taken", "Couldn't find a free short name. Try another name.")


def _jsonb(value: Any) -> Jsonb | None:
    return None if value is None else Jsonb(value)


@router.get("/agents")
async def list_agents(
    scope: CurrentScope,
    pool: Pool,
    archived: Literal["exclude", "include", "only"] = "exclude",
) -> dict[str, Any]:
    """Agents in creation order. Archived ones are left out unless asked for."""
    where: LiteralString = ""
    if archived == "exclude":
        where = " AND a.archived_at IS NULL"
    elif archived == "only":
        where = " AND a.archived_at IS NOT NULL"
    async with pool.connection() as conn:
        cur = await conn.execute(
            AGENT_SELECT + " WHERE a.project_id = %s" + where + " ORDER BY a.created_at",
            (scope.project,),
        )
        rows = [_present(row) for row in await cur.fetchall()]
        cur = await conn.execute(
            "SELECT count(*) AS n FROM agents WHERE project_id = %s AND archived_at IS NOT NULL",
            (scope.project,),
        )
        return {"agents": rows, "archived_count": (await one(cur))["n"]}


@router.get("/agents/templates")
async def list_templates(scope: CurrentScope) -> dict[str, Any]:
    """Starting points for "New agent". Declared before /agents/{agent_id}."""
    del scope
    return {"templates": [t.public() for t in templates.TEMPLATES.values()]}


@router.post("/agents", status_code=status.HTTP_201_CREATED)
async def create_agent(
    body: AgentCreate, request: Request, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    version, template = body.resolve()
    sample = body.sample_input
    if sample is None and template is not None and template.sample_input:
        sample = template.sample_input
    cases: list[dict[str, Any]] = []
    if template is not None and body.starter_cases:
        cases = list(template.starter_cases)
    specs = await snapshot(request, pool, scope.project, version.tools)
    async with pool.connection() as conn:
        try:
            agent_id = await _create_agent(
                conn,
                scope,
                name=body.name,
                slug=body.slug,
                version=version,
                cases=cases,
                tool_specs=specs,
                sample_input=sample,
                template=template.slug if template else None,
            )
        except errors.UniqueViolation:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "slug_taken",
                f"An agent with the short name {body.slug} exists. Choose another.",
            ) from None
        return await _require_agent(conn, scope, agent_id)


def _sample_version(conduit: bool, *, search: bool = False) -> VersionFields:
    if conduit and search:
        prompt, tools = sample_agent.CONDUIT_SEARCH_SYSTEM_PROMPT, sample_agent.CONDUIT_SEARCH_TOOLS
    elif conduit:
        prompt, tools = sample_agent.CONDUIT_SYSTEM_PROMPT, sample_agent.CONDUIT_TOOLS
    else:
        prompt, tools = sample_agent.SYSTEM_PROMPT, sample_agent.TOOLS
    return VersionFields(
        system_prompt=prompt,
        model=get_settings().sample_agent_model,
        tools=tools,
        max_steps=sample_agent.MAX_STEPS,
    )


@router.post("/agents/sample", status_code=status.HTTP_201_CREATED)
async def load_sample_agent(scope: CurrentScope, pool: Pool, response: Response) -> dict[str, Any]:
    """Idempotent: a second click returns the existing sample agent with 200."""
    async with pool.connection() as conn:
        try:
            agent_id = await _create_agent(
                conn,
                scope,
                name=sample_agent.NAME,
                slug=sample_agent.SLUG,
                version=_sample_version(False),
                cases=sample_agent.SAMPLE_CASES,
                sample_input=sample_agent.SAMPLE_TICKET,
                template="it-triage",
            )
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
    request: Request,
    scope: CurrentScope,
    pool: Pool,
    response: Response,
    variant: Annotated[Literal["full", "search"], Query()] = "full",
) -> dict[str, Any]:
    """Idempotent. Needs this project's Conduit agent to be granted the sample's tools
    (409 conduit_not_granted names the missing ones). variant=search: without
    reset_password, for a Conduit agent granted only search."""
    search = variant == "search"
    version = _sample_version(True, search=search)
    name = sample_agent.CONDUIT_SEARCH_NAME if search else sample_agent.CONDUIT_NAME
    slug = sample_agent.CONDUIT_SEARCH_SLUG if search else sample_agent.CONDUIT_SLUG
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT id FROM agents WHERE project_id = %s AND slug = %s",
            (scope.project, slug),
        )
        existing = await cur.fetchone()
    if existing:
        response.status_code = status.HTTP_200_OK
        agent_id = existing["id"]
    else:
        specs = await snapshot(request, pool, scope.project, version.tools)
        async with pool.connection() as conn:
            try:
                agent_id = await _create_agent(
                    conn,
                    scope,
                    name=name,
                    slug=slug,
                    version=version,
                    tool_specs=specs,
                    sample_input=sample_agent.CONDUIT_SAMPLE_TICKET,
                    template="it-triage-conduit",
                )
            except errors.UniqueViolation:
                raise HTTPException(status.HTTP_409_CONFLICT, "Created concurrently") from None
    async with pool.connection() as conn:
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


VERSION_COLUMNS = (
    "v.id, v.number, v.model, v.tools, v.max_steps, v.content_hash, v.system_prompt,"
    " v.created_at, v.output_schema, b.number AS base_version"
)


@router.get("/agents/{agent_id}")
async def get_agent(agent_id: AgentId, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        agent = await _get_agent(conn, scope, agent_id)
        if agent is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
        cur = await conn.execute(
            f"SELECT {VERSION_COLUMNS}, v.id = %s AS is_live FROM agent_versions v"
            " LEFT JOIN agent_versions b ON b.id = v.base_version_id"
            " WHERE v.agent_id = %s ORDER BY v.number DESC",
            (agent["live_version_id"], agent_id),
        )
        versions = await cur.fetchall()
        target = await rollback_target(conn, agent_id, agent["live_version_id"])
        return {
            **agent,
            "versions": versions,
            "rollback_version": target["number"] if target else None,
        }


@router.patch("/agents/{agent_id}")
async def update_agent(
    agent_id: AgentId, body: AgentUpdate, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    """Rename, set the sample input or release policy, archive or restore.

    The release policy decides how strict the gate is, so changing it needs the same
    right as promoting.
    """
    sent = body.model_fields_set
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "SELECT id, archived_at FROM agents WHERE project_id = %s AND id = %s FOR UPDATE",
                (scope.project, agent_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
            if "release_policy" in sent:
                await ensure_can_promote(conn, scope)
            sets: list[str] = []
            params: list[Any] = []
            if "name" in sent:
                if body.name is None:
                    raise ApiError(422, "name_required", "An agent needs a name.")
                sets.append("name = %s")
                params.append(body.name)
            if "sample_input" in sent:
                sets.append("sample_input = %s")
                params.append(_jsonb(body.sample_input))
            if "release_policy" in sent:
                sets.append("release_policy = %s")
                params.append(_jsonb(body.release_policy and body.release_policy.stored()))
            if "archived" in sent and body.archived is not None:
                if body.archived and row["archived_at"] is None:
                    sets.append("archived_at = now(), archived_by = %s")
                    params.append(scope.user)
                elif not body.archived:
                    sets.append("archived_at = NULL, archived_by = NULL")
            if sets:
                await conn.execute(
                    f"UPDATE agents SET {', '.join(sets)} WHERE id = %s",  # type: ignore[arg-type]
                    [*params, agent_id],
                )
        return await _require_agent(conn, scope, agent_id)


async def _run_version(
    conn: DbConn, agent: dict[str, Any], version_id: str | None
) -> dict[str, Any]:
    """The version a run uses: the one asked for (it must be this agent's), else live."""
    target = version_id or agent["live_version_id"]
    if target is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Agent has no live version")
    cur = await conn.execute(
        "SELECT id, number, model, output_schema FROM agent_versions"
        " WHERE id = %s AND agent_id = %s",
        (target, agent["id"]),
    )
    version = await cur.fetchone()
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Version not found for this agent")
    return version


@router.post("/agents/{agent_id}/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_run(
    agent_id: AgentId,
    body: RunCreate,
    request: Request,
    scope: CurrentScope,
    pool: Pool,
    idempotency_key: run_guards.IdempotencyKey = None,
) -> dict[str, Any]:
    """Queues a run. With `version_id` other than live, it's a playground run: it tries
    that version on one input and doesn't count as traffic.

    With an `Idempotency-Key` header, a repeat of the same request returns the run the
    first one made; the same key with a different request is 409.
    """
    run_id = new_id("run")
    # One transaction: the run and the job that executes it exist together or not at all.
    async with pool.connection() as conn, conn.transaction():
        agent = await _get_agent(conn, scope, agent_id)
        if agent is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
        if agent["archived_at"] is not None:
            raise archived_error()
        version = await _run_version(conn, agent, body.version_id)
        stored = stored_input(
            body.value(), version["output_schema"], ticket=body.ticket is not None
        )
        playground = version["id"] != agent["live_version_id"]
        existing = await run_guards.idempotent(conn, scope, "runs", idempotency_key)
        if existing is not None:
            same = (
                existing.agent_id == agent_id
                and existing.detail["version_id"] == version["id"]
                and existing.detail["input"] == stored
            )
            if not same:
                raise run_guards.key_reused()
            return {
                "id": existing.id,
                "status": existing.status,
                "version_id": version["id"],
                "playground": existing.detail["playground"],
                "replayed": True,
            }
        await run_guards.require_models(request, conn, scope, version["model"])
        await run_guards.creation_limits(conn, scope, "run")
        await conn.execute(
            "INSERT INTO runs (id, project_id, agent_id, version_id, input, created_by,"
            " playground, idempotency_key) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                run_id,
                scope.project,
                agent_id,
                version["id"],
                Jsonb(stored),
                scope.user,
                playground,
                idempotency_key,
            ),
        )
        await enqueue(conn, is_demo=scope.is_demo, run_id=run_id)
    return {"id": run_id, "status": "queued", "version_id": version["id"], "playground": playground}
