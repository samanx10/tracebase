"""Per-version metrics over real traffic, straight from SQL.

Computed on read from `runs`, over a fixed window. Fine at demo scale (the indexes
cover project + created_at). At real volume this becomes a rollup table written as
runs finish, so the page doesn't scan raw runs.

Traffic is what the live pointer served: eval runs and playground runs (a saved
version tried on one input) are left out, and so are archived agents.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.deps import CurrentScope, Pool

router = APIRouter(tags=["metrics"])

TRAFFIC = """r.project_id = %(project)s
  AND r.eval_id IS NULL
  AND NOT r.playground
  AND a.archived_at IS NULL
  AND r.created_at >= now() - make_interval(days => %(days)s)"""

METRICS_SQL = f"""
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
       coalesce(sum(r.cost_usd), 0)::float8 AS cost_known_usd,
       count(*) FILTER (WHERE r.cost_usd IS NULL AND r.finished_at IS NOT NULL)
         AS unpriced_runs,
       max(r.created_at) AS last_run_at
FROM runs r
JOIN agents a ON a.id = r.agent_id
JOIN agent_versions v ON v.id = r.version_id
WHERE {TRAFFIC}
GROUP BY a.id, a.name, a.live_version_id, v.id, v.number, v.model
ORDER BY a.name, v.number DESC
"""

# One row per UTC day with traffic, for the daily chart.
DAILY_SQL = f"""
SELECT (date_trunc('day', r.created_at AT TIME ZONE 'UTC'))::date AS day,
       count(*) AS runs,
       count(*) FILTER (WHERE r.status = 'failed') AS failed,
       coalesce(sum(r.cost_usd), 0)::float8 AS cost_known_usd,
       count(*) FILTER (WHERE r.cost_usd IS NULL AND r.finished_at IS NOT NULL)
         AS unpriced_runs
FROM runs r JOIN agents a ON a.id = r.agent_id
WHERE {TRAFFIC}
GROUP BY 1 ORDER BY 1
"""

# What evals cost, per day and per eval: they spend on both versions of every case.
EVAL_SPEND_SQL = """
SELECT e.id AS eval_id, a.name AS agent_name, e.created_at,
       count(r.id) AS runs,
       coalesce(sum(r.cost_usd), 0)::float8 AS cost_known_usd,
       count(r.id) FILTER (WHERE r.cost_usd IS NULL AND r.finished_at IS NOT NULL)
         AS unpriced_runs
FROM eval_runs e
JOIN agents a ON a.id = e.agent_id
LEFT JOIN runs r ON r.eval_id = e.id
WHERE e.project_id = %(project)s
  AND e.created_at >= now() - make_interval(days => %(days)s)
GROUP BY e.id, a.name, e.created_at
ORDER BY e.created_at DESC
LIMIT 50
"""


@router.get("/metrics")
async def metrics(
    scope: CurrentScope, pool: Pool, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> dict[str, Any]:
    params = {"project": scope.project, "days": days}
    async with pool.connection() as conn:
        rows = await (await conn.execute(METRICS_SQL, params)).fetchall()
        daily = await (await conn.execute(DAILY_SQL, params)).fetchall()
        evals = await (await conn.execute(EVAL_SPEND_SQL, params)).fetchall()
    for row in rows:
        finished = row["succeeded"] + row["failed"]
        row["success_rate"] = row["succeeded"] / finished if finished else None
        for q in ("p50", "p95"):
            value = row.pop(q)  # an interval: percentile_cont interpolates over intervals
            row[f"{q}_ms"] = None if value is None else round(value.total_seconds() * 1000)
        # If any finished run's cost is unknown, the total is unknown, not an undercount.
        # cost_known_usd and unpriced_runs say what is known.
        row["cost_usd"] = None if row["unpriced_runs"] else row["cost_known_usd"]
    eval_daily: dict[str, dict[str, Any]] = {}
    for e in evals:
        day = e["created_at"].date().isoformat()
        bucket = eval_daily.setdefault(
            day, {"day": day, "evals": 0, "cost_known_usd": 0.0, "unpriced_runs": 0}
        )
        bucket["evals"] += 1
        bucket["cost_known_usd"] += e["cost_known_usd"]
        bucket["unpriced_runs"] += e["unpriced_runs"]
    return {
        "days": days,
        "versions": rows,
        "daily": [{**d, "day": d["day"].isoformat()} for d in daily],
        "evals": evals,
        "eval_daily": sorted(eval_daily.values(), key=lambda d: d["day"]),
    }
