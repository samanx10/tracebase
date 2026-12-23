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


async def cancel_run(conn: DbConn, run_id: str, message: str = "Cancelled") -> bool:
    """Ends a queued or running run as cancelled and closes its open spans. Only for a
    run no worker is executing (its job is queued or gone); a running one is asked to
    stop with cancel_requested_at instead. Returns False if it had already finished."""
    totals = await run_totals(conn, run_id)
    cur = await conn.execute(
        "UPDATE runs SET status='cancelled',error_code='cancelled',error_message=%s,"
        " finished_at=now(),input_tokens=%s,output_tokens=%s,cost_usd=%s"
        " WHERE id=%s AND status IN ('queued','running')",
        (message, totals["input_tokens"], totals["output_tokens"], totals["cost_usd"], run_id),
    )
    if cur.rowcount != 1:
        return False
    await close_spans(conn, run_id, "cancelled")
    return True


async def close_spans(conn: DbConn, run_id: str, code: str) -> None:
    await conn.execute(
        "UPDATE spans SET status='error',ended_at=clock_timestamp(),"
        " duration_ms=greatest(0,round(extract(epoch FROM clock_timestamp()-started_at)"
        "*1000))::bigint,"
        " attrs=attrs || %s WHERE run_id=%s AND status='running'",
        (Jsonb({"error": code}), run_id),
    )


async def cancel_requested(conn: DbConn, run_id: str) -> bool:
    """Someone asked this run, or the eval it belongs to, to stop."""
    cur = await conn.execute(
        "SELECT r.cancel_requested_at IS NOT NULL"
        " OR coalesce(e.cancel_requested_at IS NOT NULL, false) AS stop"
        " FROM runs r LEFT JOIN eval_runs e ON e.id = r.eval_id WHERE r.id = %s",
        (run_id,),
    )
    row = await cur.fetchone()
    return bool(row and row["stop"])


async def close_eval_runs(
    conn: DbConn, eval_id: str, code: str, message: str, *, cancelled: bool = False
) -> None:
    """Ends an eval's unfinished case runs: failed with `code`, or cancelled."""
    cur = await conn.execute(
        "SELECT id FROM runs WHERE eval_id=%s AND status IN ('queued','running')",
        (eval_id,),
    )
    for row in await cur.fetchall():
        if cancelled:
            await cancel_run(conn, row["id"], message)
        else:
            await fail_run(conn, row["id"], code, message)
