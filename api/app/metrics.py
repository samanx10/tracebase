"""Per-version metrics over real traffic, straight from SQL.

STUB (Day 3, F11): computed on read from `runs`, over a fixed window. Fine at demo
scale (the indexes cover project + created_at). At real volume this becomes a
rollup table written as runs finish, so the page doesn't scan raw runs.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.deps import CurrentScope, Pool

router = APIRouter(tags=["metrics"])

METRICS_SQL = """
SELECT a.id AS agent_id, a.name AS agent_name, v.id AS version_id, v.number AS version,
       v.model, (a.live_version_id = v.id) AS is_live,
       count(*) AS runs,
       sum(r.input_tokens + r.output_tokens) AS total_tokens,
       count(*) FILTER (WHERE r.status = 'waiting_approval') AS waiting,
       count(*) FILTER (WHERE r.status = 'succeeded') AS succeeded,
       count(*) FILTER (WHERE r.status = 'failed') AS failed,
       -- Latency only over finished runs; in-flight ones have no end yet.
       percentile_cont(0.5) WITHIN GROUP (ORDER BY r.finished_at - r.started_at)
         FILTER (WHERE r.finished_at IS NOT NULL) AS p50,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY r.finished_at - r.started_at)
         FILTER (WHERE r.finished_at IS NOT NULL) AS p95,
       coalesce(avg(r.input_tokens + r.output_tokens)
         FILTER (WHERE r.finished_at IS NOT NULL), 0)::float8 AS avg_tokens,
       sum(r.cost_usd)::float8 AS cost_usd,
       -- If any finished run's cost is unknown, the total is unknown, not an undercount.
       bool_or(r.cost_usd IS NULL AND r.finished_at IS NOT NULL) AS cost_unknown,
       max(r.created_at) AS last_run_at
FROM runs r
JOIN agents a ON a.id = r.agent_id
JOIN agent_versions v ON v.id = r.version_id
WHERE r.project_id = %(project)s
  AND r.eval_id IS NULL
  AND r.created_at >= now() - make_interval(days => %(days)s)
GROUP BY a.id, a.name, a.live_version_id, v.id, v.number, v.model
ORDER BY a.name, v.number DESC
"""


@router.get("/metrics")
async def metrics(
    scope: CurrentScope, pool: Pool, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> dict[str, Any]:
    async with pool.connection() as conn:
        cur = await conn.execute(METRICS_SQL, {"project": scope.project, "days": days})
        rows = await cur.fetchall()
    for row in rows:
        finished = row["succeeded"] + row["failed"]
        row["success_rate"] = row["succeeded"] / finished if finished else None
        for q in ("p50", "p95"):
            value = row.pop(q)  # an interval: percentile_cont interpolates over intervals
            row[f"{q}_ms"] = None if value is None else round(value.total_seconds() * 1000)
        if row.pop("cost_unknown"):
            row["cost_usd"] = None
    return {"days": days, "versions": rows}
