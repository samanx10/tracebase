"""The release loop: new version, save as case, eval against live, gate, promote, roll back.

Every query is scoped to the caller's project. The live pointer only moves here,
and only with a compare-and-set, so two people promoting at once can't both win.
"""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Request, status
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from app.agents import AgentId, VersionFields, content_hash, equivalent_hashes, rollback_target
from app.conduit.routes import snapshot
from app.config import get_settings
from app.db import DbConn, new_id, one
from app.deps import CurrentScope, Pool, Scope
from app.queue import enqueue

router = APIRouter(tags=["release"])

EvalId = Annotated[str, Path(pattern=r"^evr_[0-9a-f]{12}$")]
Category = Literal["access", "network", "hardware", "software", "security", "other"]


ToolName = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{1,100}$")]


class CaseCreate(BaseModel):
    run_id: str = Field(pattern=r"^run_[0-9a-f]{12}$")
    expected_category: Category
    must_call: list[ToolName] = Field(default_factory=list, max_length=10)
    must_not_call: list[ToolName] = Field(default_factory=list, max_length=10)
    name: str | None = Field(default=None, min_length=1, max_length=120)

    @model_validator(mode="after")
    def disjoint_rules(self):
        if set(self.must_call) & set(self.must_not_call):
            raise ValueError("A tool cannot be both required and forbidden")
        return self

    def expectations(self) -> dict[str, Any]:
        expected: dict[str, Any] = {"category": self.expected_category}
        if self.must_call:
            expected["must_call"] = sorted(set(self.must_call))
        if self.must_not_call:
            expected["must_not_call"] = sorted(set(self.must_not_call))
        return expected


class EvalCreate(BaseModel):
    use_cache: bool = True
    candidate_version_id: str = Field(pattern=r"^ver_[0-9a-f]{12}$")


class PromoteBody(BaseModel):
    eval_id: str = Field(pattern=r"^evr_[0-9a-f]{12}$")


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail)


async def _lock_agent(conn: DbConn, scope: Scope, agent_id: str) -> dict[str, Any]:
    """Row-locks the agent for the rest of the transaction. 404 if it isn't the caller's."""
    cur = await conn.execute(
        "SELECT id, live_version_id FROM agents WHERE project_id = %s AND id = %s FOR UPDATE",
        (scope.project, agent_id),
    )
    agent = await cur.fetchone()
    if agent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
    return agent


async def _agent_exists(conn: DbConn, scope: Scope, agent_id: str) -> None:
    cur = await conn.execute(
        "SELECT 1 FROM agents WHERE project_id = %s AND id = %s", (scope.project, agent_id)
    )
    if await cur.fetchone() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")


# ---------------------------------------------------------------- F7: new version


@router.post("/agents/{agent_id}/versions", status_code=status.HTTP_201_CREATED)
async def create_version(
    agent_id: AgentId, body: VersionFields, request: Request, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    """A new immutable version. It doesn't serve traffic until it's promoted."""
    digest = content_hash(body)
    async with pool.connection() as conn:
        # Outside the transaction: this may call Conduit, and must not hold the agent lock.
        specs = await snapshot(request, conn, scope.project, body.tools)
    async with pool.connection() as conn, conn.transaction():
        # The lock serializes version numbering per agent: max + 1 is safe under it.
        await _lock_agent(conn, scope, agent_id)
        cur = await conn.execute(
            "SELECT number FROM agent_versions WHERE agent_id = %s AND content_hash = ANY(%s)"
            " ORDER BY number LIMIT 1",
            (agent_id, equivalent_hashes(body)),
        )
        same = await cur.fetchone()
        if same:
            raise _conflict(f"Identical to v{same['number']}. Change the prompt, model or tools.")
        cur = await conn.execute(
            "INSERT INTO agent_versions (id, agent_id, number, system_prompt, model, tools,"
            " max_steps, content_hash, created_by, tool_specs)"
            " SELECT %s, %s, coalesce(max(number), 0) + 1, %s, %s, %s, %s, %s, %s, %s"
            " FROM agent_versions WHERE agent_id = %s"
            " RETURNING id, number, model, tools, max_steps, content_hash, created_at",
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
                agent_id,
            ),
        )
        return await one(cur)


# ---------------------------------------------------------------- F6: save as case


@router.get("/agents/{agent_id}/cases")
async def list_cases(agent_id: AgentId, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        await _agent_exists(conn, scope, agent_id)
        cur = await conn.execute(
            "SELECT id, name, input, expected, source_run_id, created_at FROM eval_cases"
            " WHERE agent_id = %s ORDER BY created_at, id",
            (agent_id,),
        )
        return {"cases": await cur.fetchall()}


@router.delete("/agents/{agent_id}/cases/{case_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_case(
    agent_id: AgentId,
    case_id: Annotated[str, Path(pattern=r"^case_[0-9a-f]{12}$")],
    scope: CurrentScope,
    pool: Pool,
) -> None:
    """Remove a case from future suites. Frozen evaluations retain their evidence."""
    async with pool.connection() as conn:
        await _lock_agent(conn, scope, agent_id)
        cur = await conn.execute(
            "DELETE FROM eval_cases WHERE id=%s AND agent_id=%s AND project_id=%s",
            (case_id, agent_id, scope.project),
        )
        if not cur.rowcount:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Case not found")


@router.post("/agents/{agent_id}/cases", status_code=status.HTTP_201_CREATED)
async def save_case(
    agent_id: AgentId, body: CaseCreate, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    """Turns a run into a regression case: its ticket, plus the category a correct answer has.

    The expected category comes from the person saving it, not from the run's output:
    saving a wrong answer is how a bug becomes a test.
    """
    async with pool.connection() as conn:
        agent = await _lock_agent(conn, scope, agent_id)
        cur = await conn.execute(
            "SELECT id, input, eval_id, status, version_id FROM runs"
            " WHERE project_id = %s AND id = %s"
            " AND agent_id = %s",
            (scope.project, body.run_id, agent_id),
        )
        run = await cur.fetchone()
        if run is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found for this agent")
        if run["eval_id"] is not None:
            raise _conflict("This run was made by an eval; save the original run instead.")
        if run["status"] in ("queued", "running", "waiting_approval"):
            raise _conflict("Wait for the run to finish before saving a case.")
        if body.must_call:
            cur = await conn.execute(
                "SELECT tool FROM tool_executions WHERE run_id = %s AND ok", (body.run_id,)
            )
            missing = set(body.must_call) - {row["tool"] for row in await cur.fetchall()}
            if missing:
                raise _conflict("No successful recording for " + ", ".join(sorted(missing)))
        if run["version_id"] != agent["live_version_id"]:
            raise _conflict(
                "This run used an older version. Run the current live version before saving a case."
            )
        name = body.name or _case_name(run["input"]["ticket"])
        cur = await conn.execute(
            "INSERT INTO eval_cases (id, project_id, agent_id, name, input, expected,"
            " source_run_id, created_by, recorded_tools)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, snapshot_tools(%s))"
            " ON CONFLICT (agent_id, source_run_id) DO NOTHING"
            " RETURNING id, name, input, expected, source_run_id, created_at",
            (
                new_id("case"),
                scope.project,
                agent_id,
                name,
                Jsonb(run["input"]),
                Jsonb(body.expectations()),
                body.run_id,
                scope.user,
                body.run_id,
            ),
        )
        case = await cur.fetchone()
        if case is None:
            raise _conflict("This run is already a case.")
        return case


def _case_name(ticket: str) -> str:
    text = " ".join(ticket.split())
    return text if len(text) <= 60 else text[:59].rstrip() + "…"


# ---------------------------------------------------------------- F8 + F9: eval and gate

EVAL_SELECT = """
SELECT e.id, e.agent_id, e.status, e.verdict, e.reasons, e.case_count, e.error_message,
       e.candidate_score::float8 AS candidate_score, e.baseline_score::float8 AS baseline_score,
       e.candidate_version_id, c.number AS candidate_version,
       e.baseline_version_id, b.number AS baseline_version,
       e.created_at, e.finished_at,
       e.trials, e.use_cache, e.tolerance::float8 AS tolerance,
       a.live_version_id = e.candidate_version_id AS candidate_is_live,
       EXISTS (SELECT FROM promotions p WHERE p.eval_id=e.id) AS promotion_used,
       (e.verdict = 'pass' AND a.live_version_id = e.baseline_version_id
        AND e.trials = 3 AND suite_matches(e.id, a.id)
        AND NOT EXISTS (SELECT FROM promotions p WHERE p.eval_id=e.id)) AS promotable
FROM eval_runs e
JOIN agents a ON a.id = e.agent_id
JOIN agent_versions c ON c.id = e.candidate_version_id
JOIN agent_versions b ON b.id = e.baseline_version_id
"""


@router.post("/agents/{agent_id}/evals", status_code=status.HTTP_202_ACCEPTED)
async def start_eval(
    agent_id: AgentId, body: EvalCreate, scope: CurrentScope, pool: Pool
) -> dict[str, str]:
    eval_id = new_id("evr")
    async with pool.connection() as conn, conn.transaction():
        agent = await _lock_agent(conn, scope, agent_id)
        cur = await conn.execute(
            "SELECT 1 FROM agent_versions WHERE id = %s AND agent_id = %s",
            (body.candidate_version_id, agent_id),
        )
        if await cur.fetchone() is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Version not found for this agent")
        if body.candidate_version_id == agent["live_version_id"]:
            raise _conflict("That version is already live. Eval a new version against it.")
        if scope.is_demo:
            # Serialize the count and insert even across different agents.
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (scope.user,)
            )
            limit = get_settings().demo_eval_limit
            cur = await conn.execute(
                "SELECT count(*) AS n FROM eval_runs WHERE created_by = %s", (scope.user,)
            )
            if (await one(cur))["n"] >= limit:
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    f"Demo sessions are limited to {limit} evals. Sign in to keep going.",
                )
        await conn.execute(
            "INSERT INTO eval_runs (id, project_id, agent_id, candidate_version_id,"
            " baseline_version_id, created_by, use_cache, tolerance)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                eval_id,
                scope.project,
                agent_id,
                body.candidate_version_id,
                agent["live_version_id"],
                scope.user,
                body.use_cache,
                get_settings().gate_tolerance,
            ),
        )
        snapshot = await conn.execute(
            "INSERT INTO eval_suite (eval_id, case_id, name, input, expected,"
            " recorded_tools, created_at)"
            " SELECT %s, id, name, input, expected, recorded_tools, created_at"
            " FROM eval_cases WHERE agent_id = %s AND project_id = %s",
            (eval_id, agent_id, scope.project),
        )
        if not snapshot.rowcount:
            raise _conflict("No cases yet. Save a run as a case first.")
        await conn.execute(
            "UPDATE eval_runs SET case_count = %s WHERE id = %s", (snapshot.rowcount, eval_id)
        )
        await enqueue(conn, is_demo=scope.is_demo, eval_id=eval_id)
    return {"id": eval_id, "status": "queued"}


@router.get("/agents/{agent_id}/evals")
async def list_evals(agent_id: AgentId, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        await _agent_exists(conn, scope, agent_id)
        cur = await conn.execute(
            EVAL_SELECT + " WHERE e.agent_id = %s ORDER BY e.created_at DESC LIMIT 20",
            (agent_id,),
        )
        return {"evals": await cur.fetchall()}


@router.get("/evals/{eval_id}")
async def get_eval(eval_id: EvalId, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            EVAL_SELECT + " WHERE e.project_id = %s AND e.id = %s", (scope.project, eval_id)
        )
        ev = await cur.fetchone()
        if ev is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Eval not found")
        cur = await conn.execute(
            """SELECT s.case_id, s.name, s.expected, r.version_id, r.trial, r.cached,
                      r.score::float8 AS score, r.detail, r.run_id
               FROM eval_suite s LEFT JOIN eval_results r USING (eval_id,case_id)
               WHERE s.eval_id = %s ORDER BY s.created_at, s.case_id, r.trial""",
            (eval_id,),
        )
        cases: dict[str, dict[str, Any]] = {}
        for result in await cur.fetchall():
            case_id = result.pop("case_id")
            case = cases.setdefault(
                case_id,
                {
                    "case_id": case_id,
                    "name": result.pop("name"),
                    "expected": result.pop("expected"),
                    "candidate_trials": [],
                    "baseline_trials": [],
                },
            )
            version = result.pop("version_id")
            if version:
                side = "candidate" if version == ev["candidate_version_id"] else "baseline"
                case[f"{side}_trials"].append(result)
        for case in cases.values():
            for side in ("candidate", "baseline"):
                trials = case[f"{side}_trials"]
                complete = len(trials) == ev["trials"]
                case[f"{side}_score"] = (
                    sum(t["score"] for t in trials) / len(trials) if complete else None
                )
                # Keep the original single-trace fields useful to older clients.
                example = next((t for t in trials if not t["score"]), trials[0] if trials else {})
                case[f"{side}_detail"] = example.get("detail")
                case[f"{side}_run_id"] = example.get("run_id")
        return {**ev, "results": list(cases.values())}


# ---------------------------------------------------------------- F10: promote and roll back


@router.post("/agents/{agent_id}/promote")
async def promote(
    agent_id: AgentId, body: PromoteBody, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    """Flips the live pointer to an eval's candidate. Only a passing gate allows it."""
    async with pool.connection() as conn, conn.transaction():
        agent = await _lock_agent(conn, scope, agent_id)
        cur = await conn.execute(
            "SELECT candidate_version_id, baseline_version_id, status, verdict,"
            " trials = 3 AND suite_matches(id, agent_id) AS current_suite,"
            " EXISTS (SELECT FROM promotions p WHERE p.eval_id=eval_runs.id) AS promotion_used"
            " FROM eval_runs"
            " WHERE id = %s AND agent_id = %s",
            (body.eval_id, agent_id),
        )
        ev = await cur.fetchone()
        if ev is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Eval not found for this agent")
        if ev["status"] != "done":
            raise _conflict("The eval hasn't finished.")
        if ev["verdict"] != "pass":
            raise _conflict("The gate failed. Fix the version and run the eval again.")
        if ev["promotion_used"]:
            raise _conflict("This eval was already used for promotion. Run a new evaluation.")
        if not ev["current_suite"]:
            raise _conflict("The suite or trial policy changed. Run the eval again.")
        if ev["baseline_version_id"] != agent["live_version_id"]:
            # Someone promoted something else since: this eval compared against an old live.
            raise _conflict("The live version changed since this eval. Run it again.")
        return await _move_pointer(
            conn,
            scope,
            agent_id,
            "promote",
            agent["live_version_id"],
            ev["candidate_version_id"],
            body.eval_id,
        )


class RollbackRequest(BaseModel):
    expected_live_version_id: str = Field(pattern=r"^ver_[0-9a-f]{12}$")


@router.post("/agents/{agent_id}/rollback")
async def rollback(
    agent_id: AgentId, scope: CurrentScope, pool: Pool, body: RollbackRequest | None = None
) -> dict[str, Any]:
    """Undoes the promotion that made the current version live. No gate: rollback must be fast."""
    async with pool.connection() as conn, conn.transaction():
        agent = await _lock_agent(conn, scope, agent_id)
        if body and body.expected_live_version_id != agent["live_version_id"]:
            raise _conflict("The live version changed. Refresh before rolling back.")
        last = await rollback_target(conn, agent_id, agent["live_version_id"])
        if last is None:
            raise _conflict("Nothing to roll back: this version wasn't promoted over another.")
        return await _move_pointer(
            conn,
            scope,
            agent_id,
            "rollback",
            agent["live_version_id"],
            last["id"],
            None,
        )


async def _move_pointer(
    conn: DbConn,
    scope: Scope,
    agent_id: str,
    kind: str,
    from_version: str,
    to_version: str,
    eval_id: str | None,
) -> dict[str, Any]:
    # Compare-and-set on the old value. The row lock already serializes us; the WHERE
    # clause keeps this correct even if a caller forgets to take it.
    cur = await conn.execute(
        "UPDATE agents SET live_version_id = %s WHERE id = %s AND live_version_id = %s",
        (to_version, agent_id, from_version),
    )
    if cur.rowcount != 1:
        raise _conflict("The live version changed. Reload and try again.")
    cur = await conn.execute(
        "INSERT INTO promotions (id, agent_id, kind, from_version_id, to_version_id, eval_id,"
        " created_by) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id, kind, created_at",
        (new_id("prm"), agent_id, kind, from_version, to_version, eval_id, scope.user),
    )
    row = await one(cur)
    cur = await conn.execute(
        "SELECT (SELECT number FROM agent_versions WHERE id = %s) AS from_version,"
        " (SELECT number FROM agent_versions WHERE id = %s) AS to_version",
        (from_version, to_version),
    )
    return {**row, **await one(cur)}


@router.get("/agents/{agent_id}/promotions")
async def list_promotions(agent_id: AgentId, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        await _agent_exists(conn, scope, agent_id)
        cur = await conn.execute(
            "SELECT p.id, p.kind, p.eval_id, p.created_at,"
            " f.number AS from_version, t.number AS to_version"
            " FROM promotions p"
            " JOIN agent_versions f ON f.id = p.from_version_id"
            " JOIN agent_versions t ON t.id = p.to_version_id"
            " WHERE p.agent_id = %s ORDER BY p.created_at DESC LIMIT 20",
            (agent_id,),
        )
        return {"promotions": await cur.fetchall()}
