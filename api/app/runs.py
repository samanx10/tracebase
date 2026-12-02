"""Reading runs and their traces. Scoped to the caller's project."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Query, status

from app.deps import CurrentScope, Pool

router = APIRouter(tags=["runs"])

RunId = Annotated[str, Path(pattern=r"^run_[0-9a-f]{12}$")]

RUN_SELECT = """
SELECT r.id, r.status, r.agent_id, a.name AS agent_name, a.slug AS agent_slug,
       r.version_id, r.eval_id, v.number AS version, v.model,
       r.input, r.output, r.error_code, r.error_message,
       r.input_tokens, r.output_tokens,
       -- JSON number for clients; the column keeps exact numeric(12,6).
       r.cost_usd::float8 AS cost_usd,
       r.created_at, r.started_at, r.finished_at,
       (EXTRACT(EPOCH FROM (r.finished_at - r.started_at)) * 1000)::int AS duration_ms
FROM runs r
JOIN agents a ON a.id = r.agent_id
JOIN agent_versions v ON v.id = r.version_id
"""


@router.get("/runs")
async def list_runs(
    scope: CurrentScope,
    pool: Pool,
    agent_id: Annotated[str | None, Query(pattern=r"^agt_[0-9a-f]{12}$")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    # Eval runs are not traffic; they're listed on their eval's page.
    where, params = "r.project_id = %s AND r.eval_id IS NULL", [scope.project]
    if agent_id:
        where += " AND r.agent_id = %s"
        params.append(agent_id)
    async with pool.connection() as conn:
        cur = await conn.execute(
            f"{RUN_SELECT} WHERE {where} ORDER BY r.created_at DESC LIMIT %s", [*params, limit]
        )
        return {"runs": await cur.fetchall()}


@router.get("/runs/{run_id}")
async def get_run(run_id: RunId, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            RUN_SELECT + " WHERE r.project_id = %s AND r.id = %s", (scope.project, run_id)
        )
        run = await cur.fetchone()
        if run is None:
            # Same answer for "doesn't exist" and "another project's": no probing for ids.
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
        cur = await conn.execute(
            "SELECT id, parent_id, seq, kind, name, status, started_at, ended_at, duration_ms,"
            " input, output, attrs, input_tokens, output_tokens, cost_usd::float8 AS cost_usd"
            " FROM spans WHERE run_id = %s ORDER BY seq",
            (run_id,),
        )
        spans = await cur.fetchall()

    # Offset of each span from the run's first span: the x-position on a waterfall.
    origin = spans[0]["started_at"] if spans else None
    for span in spans:
        span["offset_ms"] = round((span["started_at"] - origin).total_seconds() * 1000)
    return {**run, "spans": spans}
