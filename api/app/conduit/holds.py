"""Calls Conduit held for approval: park the run, poll Conduit, resume with the outcome.

A person approves in Conduit, never here (handoff decision 1). When a Conduit tool
call comes back PENDING_APPROVAL, the run is parked exactly like a local approval
(`waiting_approval`, lease released, retry allowance kept), and an `approvals` row
with source='conduit' records Conduit's call_id.

The worker polls due rows with `get_call_status` (5 s, doubling to 60 s). When the
call resolves, the poller writes the outcome into `tool_executions` and re-queues
the job, so the ordinary resume path replays it. The call is never sent again: after
a decision, an identical call opens a new hold in Conduit.

- approved and executed: Conduit's result (or error) is the tool output.
- rejected or expired: a REJECTED tool error the model can read.
- approved but not executed for over a minute: `conduit_stuck`, a visible failure.
- Conduit unreachable: keep polling until the call's expiry plus a grace period,
  then treat it as expired.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from psycopg.types.json import Jsonb

from app.conduit import ConduitHub
from app.conduit.client import ConduitUnavailable, Hold
from app.db import DbPool, new_id
from app.queue import Lease, fenced
from app.runtime import checkpoint
from app.runtime.approval import ApprovalPending, park_job
from app.runtime.model import ToolCall

log = logging.getLogger(__name__)

FIRST_POLL_SECONDS = 5
MAX_POLL_SECONDS = 60
STUCK_AFTER = timedelta(seconds=60)
# Past Conduit's own expiry, how long an unreachable Conduit is given before giving up.
GRACE = timedelta(minutes=2)
# A claimed row is hidden from other pollers this long, in case this one dies mid-poll.
CLAIM_SECONDS = 120
# Used when Conduit gives no expiry (it always does today).
DEFAULT_TTL = timedelta(hours=24)


async def park(
    pool: DbPool,
    lease: Lease,
    cp: checkpoint.Checkpoint,
    index: int,
    call: ToolCall,
    hold: Hold,
) -> None:
    """Records the hold and releases the job. Always raises ApprovalPending."""
    run_id = lease.run_id
    assert run_id is not None
    expires = hold.expires_at or datetime.now(UTC) + DEFAULT_TTL
    async with fenced(pool, lease) as conn:
        await checkpoint.save(conn, run_id, cp)
        await conn.execute(
            "INSERT INTO approvals (id, run_id, step, call_index, tool, args, expires_at,"
            " source, external_call_id, audit_id, next_poll_at, poll_interval_s)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, 'conduit', %s, %s,"
            " clock_timestamp() + %s * interval '1 second', %s)",
            (
                new_id("apr"),
                run_id,
                cp.step,
                index,
                call.name,
                Jsonb(call.args),
                expires,
                hold.call_id,
                hold.audit_id,
                FIRST_POLL_SECONDS,
                FIRST_POLL_SECONDS,
            ),
        )
        await park_job(conn, lease, run_id)
    raise ApprovalPending


async def poll_due(pool: DbPool, hub: ConduitHub, *, limit: int = 20) -> int:
    """Polls every due hold once. Returns how many it looked at."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "UPDATE approvals p SET next_poll_at = clock_timestamp() + %s * interval '1 second'"
            " FROM runs r WHERE r.id = p.run_id AND p.id IN ("
            "  SELECT id FROM approvals WHERE source = 'conduit' AND decision = 'pending'"
            "  AND next_poll_at <= clock_timestamp() ORDER BY next_poll_at LIMIT %s"
            "  FOR UPDATE SKIP LOCKED)"
            " RETURNING p.id, p.run_id, p.step, p.call_index, p.tool, p.args,"
            " p.external_call_id, p.expires_at, p.poll_interval_s,"
            " p.approved_unexecuted_since, r.project_id",
            (CLAIM_SECONDS, limit),
        )
        rows = await cur.fetchall()
    for row in rows:
        try:
            await _poll_one(pool, hub, row)
        except Exception:
            log.exception("polling Conduit call %s failed", row["external_call_id"])
    return len(rows)


async def _poll_one(pool: DbPool, hub: ConduitHub, row: dict[str, Any]) -> None:
    now = datetime.now(UTC)
    try:
        connection = await hub.connection(pool, row["project_id"])
        if connection is None:
            raise ConduitUnavailable("conduit_not_connected", "Conduit was disconnected.")
        status = await hub.client.call_status(
            connection, row["external_call_id"], trace_id=row["run_id"]
        )
    except ConduitUnavailable as exc:
        if now > row["expires_at"] + GRACE:
            await _resolve(
                pool,
                row,
                "expired",
                _rejected("expired", f"Conduit could not confirm a decision ({exc.code})."),
                ok=False,
            )
        else:
            await _reschedule(pool, row, _backoff(row))
        return

    state = status.get("status")
    if state == "approved" and status.get("executed"):
        error = status.get("error")
        if error:
            result: dict[str, Any] = {
                "error": "ERROR",
                "message": str(error)[:500],
                "source": "conduit",
            }
        else:
            value = status.get("result")
            result = value if isinstance(value, dict) else {"value": value}
        await _resolve(pool, row, "approved", result, ok=not error)
    elif state == "approved":
        since = row["approved_unexecuted_since"] or now
        if now - since > STUCK_AFTER:
            await _resolve(
                pool,
                row,
                "approved",
                {
                    "error": "conduit_stuck",
                    "message": "Conduit approved this call but has not run it. Its outcome is"
                    " unknown; check the account before trying again.",
                    "source": "conduit",
                },
                ok=False,
            )
        else:
            await _reschedule(pool, row, FIRST_POLL_SECONDS, approved_since=since)
    elif state in ("rejected", "expired"):
        await _resolve(
            pool,
            row,
            "denied" if state == "rejected" else "expired",
            _rejected(state, status.get("reason")),
            ok=False,
        )
    elif now > row["expires_at"] + GRACE:
        await _resolve(pool, row, "expired", _rejected("expired", None), ok=False)
    else:
        await _reschedule(pool, row, _backoff(row))


def _rejected(state: str, reason: Any) -> dict[str, Any]:
    message = (
        "A reviewer in Conduit rejected this call. Do not retry it."
        if state == "rejected"
        else "Nobody approved this call in Conduit before it expired. Do not retry it."
    )
    out: dict[str, Any] = {"error": "REJECTED", "status": state, "message": message}
    if reason:
        out["reason"] = str(reason)[:300]
    out["source"] = "conduit"
    return out


def _backoff(row: dict[str, Any]) -> int:
    return min((row["poll_interval_s"] or FIRST_POLL_SECONDS) * 2, MAX_POLL_SECONDS)


async def _reschedule(
    pool: DbPool, row: dict[str, Any], seconds: int, *, approved_since: datetime | None = None
) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE approvals SET next_poll_at = clock_timestamp() + %s * interval '1 second',"
            " poll_interval_s = %s, approved_unexecuted_since = %s"
            " WHERE id = %s AND decision = 'pending'",
            (seconds, seconds, approved_since, row["id"]),
        )


async def _resolve(
    pool: DbPool, row: dict[str, Any], decision: str, result: dict[str, Any], *, ok: bool
) -> None:
    """Writes the outcome where the resumed run will replay it, then re-queues the job."""
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "UPDATE approvals SET decision = %s, decided_by = 'conduit', decided_at = now(),"
            " next_poll_at = NULL WHERE id = %s AND decision = 'pending'",
            (decision, row["id"]),
        )
        if cur.rowcount != 1:
            return  # cancelled in Tracebase meanwhile
        cur = await conn.execute(
            "UPDATE tool_executions SET status = 'done', result = %s, ok = %s,"
            " finished_at = now() WHERE run_id = %s AND step = %s AND call_index = %s",
            (Jsonb(result), ok, row["run_id"], row["step"], row["call_index"]),
        )
        if cur.rowcount == 0:
            await conn.execute(
                "INSERT INTO tool_executions (run_id, step, call_index, tool, args, status,"
                " result, ok, finished_at) VALUES (%s, %s, %s, %s, %s, 'done', %s, %s, now())",
                (
                    row["run_id"],
                    row["step"],
                    row["call_index"],
                    row["tool"],
                    Jsonb(row["args"]),
                    Jsonb(result),
                    ok,
                ),
            )
        await conn.execute(
            "UPDATE jobs SET status = 'queued', run_after = now()"
            " WHERE run_id = %s AND status = 'waiting_approval'",
            (row["run_id"],),
        )
        await conn.execute(
            "UPDATE runs SET status = 'queued' WHERE id = %s AND status = 'waiting_approval'",
            (row["run_id"],),
        )
