"""Park a job before starting a high-risk call. Only its exact checkpoint may resume."""

import logging

from psycopg.types.json import Jsonb

from app import notify
from app.config import get_settings
from app.db import DbConn, DbPool, new_id
from app.queue import Lease, fenced
from app.runtime import checkpoint
from app.runtime.model import ToolCall
from app.runtime.termination import cancel_requested, run_totals

log = logging.getLogger(__name__)


class ApprovalPending(Exception):
    """The job has released its lease and is waiting for a person."""


async def review(
    pool: DbPool, lease: Lease, cp: checkpoint.Checkpoint, index: int, call: ToolCall
) -> dict[str, str]:
    run_id = lease.run_id
    assert run_id is not None
    async with fenced(pool, lease) as conn:
        cur = await conn.execute(
            "SELECT id, decision, tool, args FROM approvals"
            " WHERE run_id=%s AND step=%s AND call_index=%s",
            (run_id, cp.step, index),
        )
        row = await cur.fetchone()
        if row:
            if (
                row["tool"] != call.name
                or row["args"] != call.args
                or row["decision"] not in ("approved", "denied")
            ):
                raise ValueError("Approval does not match the pending call")
            return {"approval": row["decision"], "approval_id": row["id"]}

        # A cancel that arrived since the loop last checked: stop instead of asking a
        # person to approve a call nobody will run. (The cancel holds the job row while
        # it decides, so it either sees this run parked or this sees the request.)
        if await cancel_requested(conn, run_id):
            return {"approval": "cancelled"}

        # Earlier calls in a multi-call turn may already have returned.
        await checkpoint.save(conn, run_id, cp)
        approval_id = new_id("apr")
        await conn.execute(
            "INSERT INTO approvals (id,run_id,step,call_index,tool,args,expires_at)"
            " VALUES (%s,%s,%s,%s,%s,%s,now()+%s*interval '1 second')",
            (
                approval_id,
                run_id,
                cp.step,
                index,
                call.name,
                Jsonb(call.args),
                get_settings().demo_approval_ttl_seconds
                if lease.is_demo
                else get_settings().approval_ttl_seconds,
            ),
        )
        await park_job(conn, lease, run_id)
        await notify.approval_requested(conn, approval_id)
    raise ApprovalPending


async def park_job(conn: DbConn, lease: Lease, run_id: str) -> None:
    """Marks the run and its job as waiting for a person and releases the lease."""
    totals = await run_totals(conn, run_id)
    await conn.execute(
        "UPDATE runs SET status='waiting_approval',input_tokens=%s,output_tokens=%s,cost_usd=%s"
        " WHERE id=%s",
        (totals["input_tokens"], totals["output_tokens"], totals["cost_usd"], run_id),
    )
    # Waiting for a human doesn't consume the job's retry allowance.
    await conn.execute(
        "UPDATE jobs SET status='waiting_approval', attempts=attempts-1,"
        " lease_token=NULL, lease_owner=NULL, lease_until=NULL WHERE id=%s",
        (lease.job_id,),
    )


async def cancel_waiting(conn: DbConn, run_id: str, reason: str) -> None:
    totals = await run_totals(conn, run_id)
    cur = await conn.execute(
        "UPDATE jobs SET status='done',finished_at=now()"
        " WHERE run_id=%s AND status='waiting_approval'",
        (run_id,),
    )
    if cur.rowcount != 1:
        raise RuntimeError("Approval job is no longer waiting")
    cur = await conn.execute(
        "UPDATE runs SET status='cancelled',finished_at=now(),error_code=%s,"
        " input_tokens=%s,output_tokens=%s,cost_usd=%s"
        " WHERE id=%s AND status='waiting_approval'",
        (reason, totals["input_tokens"], totals["output_tokens"], totals["cost_usd"], run_id),
    )
    if cur.rowcount != 1:
        raise RuntimeError("Approval run is no longer waiting")
    await conn.execute(
        "UPDATE spans SET status='error',ended_at=clock_timestamp(),"
        " duration_ms=greatest(0,extract(epoch FROM clock_timestamp()-started_at)*1000)::bigint,"
        " attrs=attrs || %s WHERE run_id=%s AND status='running'",
        (Jsonb({"error": reason}), run_id),
    )


async def expire_pending(pool: DbPool) -> int:
    """Expires due approvals and cancels their runs. Each row commits on its own
    savepoint: a row whose run is no longer waiting (an inconsistency, or a race with a
    cancel) is marked expired and skipped with a warning, instead of rolling back, and
    then blocking, every other expiry."""
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            # Conduit's holds expire in Conduit; app/conduit/holds.py polls them.
            "SELECT id,run_id FROM approvals WHERE decision='pending' AND source='tracebase'"
            " AND expires_at<=clock_timestamp()"
            " ORDER BY expires_at LIMIT 100 FOR UPDATE SKIP LOCKED"
        )
        rows = await cur.fetchall()
        for row in rows:
            expire = (
                "UPDATE approvals SET decision='expired',decided_by='system',decided_at=now()"
                " WHERE id=%s"
            )
            try:
                async with conn.transaction():
                    await conn.execute(expire, (row["id"],))
                    await cancel_waiting(conn, row["run_id"], "approval_expired")
            except Exception:
                log.warning(
                    "approval %s expired but run %s wasn't waiting for it; marked expired only",
                    row["id"],
                    row["run_id"],
                    exc_info=True,
                )
                async with conn.transaction():
                    await conn.execute(expire, (row["id"],))
        return len(rows)
