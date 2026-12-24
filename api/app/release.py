"""The release loop: new version, save as case, eval against live, gate, promote, roll back.

Every query is scoped to the caller's project. The live pointer only moves here,
and only with a compare-and-set, so two people promoting at once can't both win.
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Query, Request, status
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app import cases_io, run_guards
from app.agents import (
    AgentId,
    VersionCreate,
    archived_error,
    content_hash,
    equivalent_hashes,
    rollback_target,
)
from app.cases_io import CASE_COLUMNS, Expectation, case_name, lock_agent, present
from app.conduit.routes import snapshot
from app.config import get_settings
from app.db import DbConn, new_id, one
from app.deps import CurrentScope, Pool, Scope
from app.errors import ApiError
from app.queue import enqueue
from app.release_access import ensure_can_promote

router = APIRouter(tags=["release"])
router.include_router(cases_io.router)

EvalId = Annotated[str, Path(pattern=r"^evr_[0-9a-f]{12}$")]
# Keyset paging for eval and promotion lists: the last row's created_at and id.
Before = Annotated[
    str | None, Query(max_length=120, pattern=r"^[0-9T:.+\-Z ]+\|[a-z]{3}_[0-9a-f]{12}$")
]

# The gate needs this many trials when an agent has no release policy.
DEFAULT_TRIALS = 3


class CaseCreate(Expectation):
    """Saves a finished run as a case. With `input_only`, a run of an older version can
    be saved too: its input is kept, but not its tool recordings, which that version
    made."""

    run_id: str = Field(pattern=r"^run_[0-9a-f]{12}$")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    input_only: bool = False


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
        "SELECT id, live_version_id, archived_at, release_policy FROM agents"
        " WHERE project_id = %s AND id = %s FOR UPDATE",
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


def _page(before: str | None) -> tuple[datetime, str] | None:
    if before is None:
        return None
    at, _, row_id = before.partition("|")
    try:
        return datetime.fromisoformat(at), row_id
    except ValueError:
        raise ApiError(
            422, "invalid_cursor", "Invalid cursor. Start from the first page."
        ) from None


def _cursor(rows: list[dict[str, Any]], limit: int) -> str | None:
    if len(rows) <= limit:
        return None
    last = rows[limit - 1]
    return f"{last['created_at'].isoformat()}|{last['id']}"


# ---------------------------------------------------------------- F7: new version


@router.post("/agents/{agent_id}/versions", status_code=status.HTTP_201_CREATED)
async def create_version(
    agent_id: AgentId, body: VersionCreate, request: Request, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    """A new immutable version. It doesn't serve traffic until it's promoted."""
    # Before taking a connection for the transaction: this may call Conduit, and must
    # not hold the agent lock.
    specs = await snapshot(request, pool, scope.project, body.tools, agent_id=agent_id)
    digest = content_hash(body, tool_specs=specs)
    async with pool.connection() as conn, conn.transaction():
        # The lock serializes version numbering per agent: max + 1 is safe under it.
        agent = await _lock_agent(conn, scope, agent_id)
        if agent["archived_at"] is not None:
            raise archived_error()
        if body.base_version_id is not None:
            cur = await conn.execute(
                "SELECT 1 FROM agent_versions WHERE id = %s AND agent_id = %s",
                (body.base_version_id, agent_id),
            )
            if await cur.fetchone() is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Base version not found")
        cur = await conn.execute(
            "SELECT number FROM agent_versions WHERE agent_id = %s AND content_hash = ANY(%s)"
            " AND tool_specs = %s ORDER BY number LIMIT 1",
            (agent_id, equivalent_hashes(body, specs), Jsonb(specs)),
        )
        same = await cur.fetchone()
        if same:
            raise ApiError(
                409,
                "identical_version",
                f"Identical to v{same['number']}. Change the prompt, model, tools or output.",
            )
        contract = body.contract()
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
                None if contract is None else Jsonb(contract),
                body.base_version_id,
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
            f"SELECT {CASE_COLUMNS} FROM eval_cases"  # type: ignore[arg-type]
            " WHERE agent_id = %s ORDER BY created_at, id",
            (agent_id,),
        )
        return {"cases": [present(c) for c in await cur.fetchall()]}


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
    """Turns a run into a regression case: its input, plus what a correct answer says.

    The expectation comes from the person saving it, not from the run's output:
    saving a wrong answer is how a bug becomes a test.
    """
    try:
        expected = body.stored()
    except ValueError as exc:
        raise ApiError(422, "invalid_expectations", str(exc)) from None
    async with pool.connection() as conn, conn.transaction():
        agent = await lock_agent(conn, scope, agent_id)
        if agent["archived_at"] is not None:
            raise archived_error()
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
        older = run["version_id"] != agent["live_version_id"]
        if older and not body.input_only:
            raise ApiError(
                409,
                "older_version",
                "This run used an older version, so its tool recordings don't match live."
                " Save its input only, or run the live version and save that run.",
            )
        if not older:
            # XDX-13: a Conduit hiccup is not an outcome to replay in every eval. An
            # input-only case records no tool results, so it is unaffected.
            cur = await conn.execute(
                "SELECT 1 FROM spans WHERE run_id = %s"
                " AND attrs @> '{\"conduit_transient\": true}' LIMIT 1",
                (body.run_id,),
            )
            if await cur.fetchone():
                raise _conflict(
                    "A Conduit call in this run failed on a temporary error (Conduit was"
                    " unreachable or busy). Run it again, then save that run as a case."
                )
        if body.must_call and not older:
            cur = await conn.execute(
                "SELECT tool FROM tool_executions WHERE run_id = %s AND ok", (body.run_id,)
            )
            missing = set(body.must_call) - {row["tool"] for row in await cur.fetchall()}
            if missing:
                raise _conflict("No successful recording for " + ", ".join(sorted(missing)))
        name = body.name or case_name(run["input"])
        recorded = "'{}'::jsonb" if older else "snapshot_tools(%s)"
        params: list[Any] = [
            new_id("case"),
            scope.project,
            agent_id,
            name,
            Jsonb(run["input"]),
            Jsonb(expected),
            body.run_id,
            scope.user,
        ]
        if not older:
            params.append(body.run_id)
        cur = await conn.execute(
            "INSERT INTO eval_cases (id, project_id, agent_id, name, input, expected,"
            f" source_run_id, created_by, source, recorded_tools)"
            f" VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'run', {recorded})"  # type: ignore[arg-type]
            " ON CONFLICT (agent_id, source_run_id) DO NOTHING"
            f" RETURNING {CASE_COLUMNS}",
            params,
        )
        case = await cur.fetchone()
        if case is None:
            raise _conflict("This run is already a case.")
        return {**present(case), "input_only": older}


# ---------------------------------------------------------------- F8 + F9: eval and gate

# The gate needs the agent's trial count (and tolerance and cost limit, when set), so
# changing the policy stales passing evals just as editing the suite does.
POLICY_MATCHES = """(
    e.trials = coalesce((a.release_policy->>'trials')::int, 3)
    AND (a.release_policy->>'tolerance' IS NULL
         OR e.tolerance = (a.release_policy->>'tolerance')::numeric)
    AND (NOT coalesce(a.release_policy ? 'max_cost_increase', false)
         OR e.max_cost_increase IS NOT DISTINCT FROM
            (a.release_policy->>'max_cost_increase')::numeric)
)"""

EVAL_SELECT = f"""
SELECT e.id, e.agent_id, a.name AS agent_name, e.status, e.verdict, e.reasons, e.case_count,
       e.error_message,
       e.candidate_score::float8 AS candidate_score, e.baseline_score::float8 AS baseline_score,
       e.candidate_version_id, c.number AS candidate_version,
       e.baseline_version_id, b.number AS baseline_version,
       e.created_at, e.finished_at, e.cancel_requested_at,
       e.trials, e.use_cache, e.tolerance::float8 AS tolerance,
       e.max_cost_increase::float8 AS max_cost_increase,
       e.candidate_cost_usd::float8 AS candidate_cost_usd,
       e.baseline_cost_usd::float8 AS baseline_cost_usd,
       a.live_version_id = e.candidate_version_id AS candidate_is_live,
       EXISTS (SELECT FROM promotions p WHERE p.eval_id=e.id) AS promotion_used,
       {POLICY_MATCHES} AS policy_matches,
       suite_matches(e.id, a.id) AS suite_matches,
       (e.verdict = 'pass' AND a.live_version_id = e.baseline_version_id
        AND {POLICY_MATCHES} AND suite_matches(e.id, a.id)
        AND NOT EXISTS (SELECT FROM promotions p WHERE p.eval_id=e.id)) AS promotable
FROM eval_runs e
JOIN agents a ON a.id = e.agent_id
JOIN agent_versions c ON c.id = e.candidate_version_id
JOIN agent_versions b ON b.id = e.baseline_version_id
"""


def _policy(agent: dict[str, Any]) -> tuple[int, float, float | None]:
    """(trials per case, allowed mean drop, allowed cost increase or None for no limit)."""
    policy = agent.get("release_policy") or {}
    trials = int(policy.get("trials", DEFAULT_TRIALS))
    tolerance = policy.get("tolerance")
    settings = get_settings()
    cost = policy.get("max_cost_increase", settings.gate_max_cost_increase)
    return (
        trials,
        float(settings.gate_tolerance if tolerance is None else tolerance),
        None if cost is None else float(cost),
    )


@router.post("/agents/{agent_id}/evals", status_code=status.HTTP_202_ACCEPTED)
async def start_eval(
    agent_id: AgentId,
    body: EvalCreate,
    request: Request,
    scope: CurrentScope,
    pool: Pool,
    idempotency_key: run_guards.IdempotencyKey = None,
) -> dict[str, Any]:
    eval_id = new_id("evr")
    async with pool.connection() as conn, conn.transaction():
        agent = await _lock_agent(conn, scope, agent_id)
        if agent["archived_at"] is not None:
            raise archived_error()
        existing = await run_guards.idempotent(conn, scope, "eval_runs", idempotency_key)
        if existing is not None:
            if (
                existing.agent_id != agent_id
                or existing.detail["candidate_version_id"] != body.candidate_version_id
            ):
                raise run_guards.key_reused()
            return {"id": existing.id, "status": existing.status, "replayed": True}
        cur = await conn.execute(
            "SELECT model FROM agent_versions WHERE id = %s AND agent_id = %s",
            (body.candidate_version_id, agent_id),
        )
        candidate = await cur.fetchone()
        if candidate is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Version not found for this agent")
        if body.candidate_version_id == agent["live_version_id"]:
            raise _conflict("That version is already live. Eval a new version against it.")
        cur = await conn.execute(
            "SELECT model FROM agent_versions WHERE id = %s", (agent["live_version_id"],)
        )
        baseline = await one(cur)
        await run_guards.require_models(request, conn, scope, candidate["model"], baseline["model"])
        await run_guards.creation_limits(conn, scope, "eval")
        trials, tolerance, max_cost_increase = _policy(agent)
        await conn.execute(
            "INSERT INTO eval_runs (id, project_id, agent_id, candidate_version_id,"
            " baseline_version_id, created_by, use_cache, tolerance, max_cost_increase, trials,"
            " idempotency_key) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                eval_id,
                scope.project,
                agent_id,
                body.candidate_version_id,
                agent["live_version_id"],
                scope.user,
                body.use_cache,
                tolerance,
                max_cost_increase,
                trials,
                idempotency_key,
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
async def list_evals(
    agent_id: AgentId,
    scope: CurrentScope,
    pool: Pool,
    before: Before = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    """Newest first. Pass `next_cursor` back as `before` for the next page."""
    page = _page(before)
    async with pool.connection() as conn:
        await _agent_exists(conn, scope, agent_id)
        where = " WHERE e.agent_id = %s"
        params: list[Any] = [agent_id]
        if page:
            where += " AND (e.created_at, e.id) < (%s, %s)"
            params.extend(page)
        cur = await conn.execute(
            EVAL_SELECT + where + " ORDER BY e.created_at DESC, e.id DESC LIMIT %s",  # type: ignore[arg-type]
            [*params, limit + 1],
        )
        rows = await cur.fetchall()
        return {"evals": rows[:limit], "next_cursor": _cursor(rows, limit)}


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
        # Spend of this eval's runs; null when any model in them has no price.
        cur = await conn.execute(
            "SELECT count(*) AS runs, sum(cost_usd)::float8 AS cost_usd,"
            " count(*) FILTER (WHERE cost_usd IS NULL AND finished_at IS NOT NULL) AS unpriced,"
            " coalesce(sum(input_tokens + output_tokens), 0) AS tokens"
            " FROM runs WHERE eval_id = %s",
            (eval_id,),
        )
        spend = await one(cur)
        return {**ev, "spend": spend, "results": list(cases.values())}


# ---------------------------------------------------------------- F10: promote and roll back


@router.post("/agents/{agent_id}/promote")
async def promote(
    agent_id: AgentId, body: PromoteBody, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    """Flips the live pointer to an eval's candidate. Only a passing gate allows it."""
    async with pool.connection() as conn, conn.transaction():
        agent = await _lock_agent(conn, scope, agent_id)
        await ensure_can_promote(conn, scope)
        if agent["archived_at"] is not None:
            raise archived_error()
        cur = await conn.execute(
            "SELECT e.candidate_version_id, e.baseline_version_id, e.status, e.verdict,"
            f" {POLICY_MATCHES} AND suite_matches(e.id, e.agent_id) AS current_suite,"
            " EXISTS (SELECT FROM promotions p WHERE p.eval_id=e.id) AS promotion_used"
            " FROM eval_runs e JOIN agents a ON a.id = e.agent_id"
            " WHERE e.id = %s AND e.agent_id = %s",  # type: ignore[arg-type]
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
        await ensure_can_promote(conn, scope)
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
async def list_promotions(
    agent_id: AgentId,
    scope: CurrentScope,
    pool: Pool,
    before: Before = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    """Newest first. Pass `next_cursor` back as `before` for the next page."""
    page = _page(before)
    async with pool.connection() as conn:
        await _agent_exists(conn, scope, agent_id)
        where = " WHERE p.agent_id = %s"
        params: list[Any] = [agent_id]
        if page:
            where += " AND (p.created_at, p.id) < (%s, %s)"
            params.extend(page)
        cur = await conn.execute(
            "SELECT p.id, p.kind, p.eval_id, p.created_at,"
            " f.number AS from_version, t.number AS to_version"
            " FROM promotions p"
            " JOIN agent_versions f ON f.id = p.from_version_id"
            " JOIN agent_versions t ON t.id = p.to_version_id"
            + where  # type: ignore[operator]
            + " ORDER BY p.created_at DESC, p.id DESC LIMIT %s",
            [*params, limit + 1],
        )
        rows = await cur.fetchall()
        return {"promotions": rows[:limit], "next_cursor": _cursor(rows, limit)}
