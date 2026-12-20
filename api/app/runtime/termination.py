"""Close abandoned runs and preserve the usage recorded before they stopped."""

from typing import Any

from psycopg.types.json import Jsonb

from app.db import DbConn, one


async def run_totals(conn: DbConn, run_id: str) -> dict[str, Any]:
    cur = await conn.execute(
        "SELECT coalesce(sum(input_tokens) FILTER (WHERE status='ok'),0)::int AS input_tokens,"
        " coalesce(sum(output_tokens) FILTER (WHERE status='ok'),0)::int AS output_tokens,"
        " CASE WHEN count(*) FILTER (WHERE status<>'ok' AND attrs ? 'reserved_tokens') > 0"
        " THEN NULL WHEN coalesce(bool_and(cost_usd IS NOT NULL) FILTER (WHERE status='ok'),true)"
        " THEN coalesce(sum(cost_usd) FILTER (WHERE status='ok'),0) END AS cost_usd"
        " FROM spans WHERE run_id=%s AND kind='llm'",
        (run_id,),
    )
    return await one(cur)


async def fail_run(conn: DbConn, run_id: str, code: str, message: str) -> None:
    totals = await run_totals(conn, run_id)
    await conn.execute(
        "UPDATE runs SET status='failed',error_code=%s,error_message=%s,finished_at=now(),"
        " input_tokens=%s,output_tokens=%s,cost_usd=%s"
        " WHERE id=%s AND status IN ('queued','running')",
        (
            code,
            message,
            totals["input_tokens"],
            totals["output_tokens"],
            totals["cost_usd"],
            run_id,
        ),
    )
    await conn.execute(
        "UPDATE spans SET status='error',ended_at=clock_timestamp(),"
        " duration_ms=greatest(0,round(extract(epoch FROM clock_timestamp()-started_at)"
        "*1000))::bigint,"
        " attrs=attrs || %s WHERE run_id=%s AND status='running'",
        (Jsonb({"error": code}), run_id),
    )


async def close_eval_runs(conn: DbConn, eval_id: str, code: str, message: str) -> None:
    cur = await conn.execute(
        "SELECT id FROM runs WHERE eval_id=%s AND status IN ('queued','running')",
        (eval_id,),
    )
    for row in await cur.fetchall():
        await fail_run(conn, row["id"], code, message)
