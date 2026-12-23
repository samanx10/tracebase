"""Calls Conduit held for approval: park the run, poll Conduit, resume with the outcome.

A person approves in Conduit, never here (handoff decision 1). When a Conduit tool
call comes back PENDING_APPROVAL, the run is parked exactly like a local approval
(`waiting_approval`, lease released, retry allowance kept), and an `approvals` row
with source='conduit' records Conduit's call_id.

The worker polls due rows with `get_call_status` (5 s, doubling to 60 s; at most 15 s
while someone has the run page open, see `refresh`). Polls run at most
POLL_CONCURRENCY at a time and each gets CALL_TIMEOUT_SECONDS, so a Conduit that
stops answering delays only its own holds. When the call resolves, the poller writes
the outcome into `tool_executions` and re-queues the job, so the ordinary resume path
replays it. The call is never sent again: after a decision, an identical call opens
a new hold in Conduit.

- approved and executed: Conduit's result (or error) is the tool output.
- rejected, expired or withdrawn: a REJECTED tool error the model can read.
- approved but not executed for over a minute: `conduit_stuck`, a visible failure.
- execution_unknown: Conduit stopped before recording what the tool did.
- Conduit unreachable: keep polling until the call's expiry plus a grace period,
  then treat it as expired.

Withdrawing. When a run is cancelled while Conduit holds its call, `withdraw` asks
Conduit to withdraw the call (`withdraw_call`), so nobody can approve it afterwards.
It is best effort and never blocks the cancel: `withdraw_state` is pending until
Conduit confirms, and the poller retries with backoff. If Conduit had already
approved the call, the withdrawal fails and says so.

Disconnecting Conduit resolves the holds that used that connection as
`disconnected` (the run resumes with a clear tool error) and withdraws them while the
credentials are still in hand.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, LiteralString

from psycopg.types.json import Jsonb

from app import notify
from app.conduit import ConduitHub
from app.conduit.client import ConduitUnavailable, Connection, Hold
from app.db import DbConn, DbPool, new_id
from app.queue import Lease, fenced
from app.runtime import checkpoint
from app.runtime.approval import ApprovalPending, cancel_waiting, park_job
from app.runtime.model import ToolCall

log = logging.getLogger(__name__)

FIRST_POLL_SECONDS = 5
MAX_POLL_SECONDS = 60
# While a run page is open (watched_until in the future), polls are at most this far apart.
WATCHED_POLL_SECONDS = 15
# How long one heartbeat from a run page counts as "someone is watching".
WATCH_SECONDS = 30
# "Check Conduit now" polls inline at most this often per hold.
MIN_REFRESH_SECONDS = 2
STUCK_AFTER = timedelta(seconds=60)
# Past Conduit's own expiry, how long an unreachable Conduit is given before giving up.
GRACE = timedelta(minutes=2)
# A claimed row is hidden from other pollers this long, in case this one dies mid-poll.
CLAIM_SECONDS = 120
# Used when Conduit gives no expiry (it always does today).
DEFAULT_TTL = timedelta(hours=24)
POLL_CONCURRENCY = 5
CALL_TIMEOUT_SECONDS = 5.0
# Withdraw retries: seconds before each further attempt. After the last, it failed.
WITHDRAW_BACKOFF = (5, 15, 60, 300)


async def park(
    pool: DbPool,
    lease: Lease,
    cp: checkpoint.Checkpoint,
    index: int,
    call: ToolCall,
    hold: Hold,
    *,
    hub: ConduitHub | None = None,
) -> None:
    """Records the hold and releases the job. Always raises ApprovalPending.

    A cancel can arrive while the call is with Conduit (the run is `running`, so the
    cancel only asks it to stop). The hold is then recorded as already cancelled, the
    run ends here, and the call is withdrawn in Conduit, so nobody can approve it
    afterwards. The cancel holds the job row while it decides, so it either sees this
    run parked or this transaction sees the request."""
    run_id = lease.run_id
    assert run_id is not None
    expires = hold.expires_at or datetime.now(UTC) + DEFAULT_TTL
    approval_id = new_id("apr")
    async with fenced(pool, lease) as conn:
        await checkpoint.save(conn, run_id, cp)
        cur = await conn.execute(
            "SELECT cancel_requested_at IS NOT NULL AS stop, cancel_requested_by"
            " FROM runs WHERE id = %s",
            (run_id,),
        )
        run = await cur.fetchone()
        stop = bool(run and run["stop"])
        await conn.execute(
            "INSERT INTO approvals (id, run_id, step, call_index, tool, args, expires_at,"
            " source, external_call_id, audit_id, next_poll_at, poll_interval_s,"
            " decision, decided_at, decided_by)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, 'conduit', %s, %s,"
            " CASE WHEN %s THEN NULL ELSE clock_timestamp() + %s * interval '1 second' END,"
            " %s, %s, CASE WHEN %s THEN now() END, %s)",
            (
                approval_id,
                run_id,
                cp.step,
                index,
                call.name,
                Jsonb(call.args),
                expires,
                hold.call_id,
                hold.audit_id,
                stop,
                FIRST_POLL_SECONDS,
                FIRST_POLL_SECONDS,
                "cancelled" if stop else "pending",
                stop,
                (run["cancel_requested_by"] or "system") if stop and run else None,
            ),
        )
        await park_job(conn, lease, run_id)
        if stop:
            await cancel_waiting(conn, run_id, "cancelled")
        else:
            await notify.approval_requested(conn, approval_id)
    if stop:
        # After the commit; what this doesn't finish, withdraw_due retries.
        await withdraw_best_effort(pool, hub, run_id)
    raise ApprovalPending


POLL_COLUMNS = (
    " RETURNING p.id, p.run_id, p.step, p.call_index, p.tool, p.args,"
    " p.external_call_id, p.expires_at, p.poll_interval_s, p.watched_until,"
    " p.approved_unexecuted_since, r.project_id, r.agent_id"
)


async def poll_due(pool: DbPool, hub: ConduitHub, *, limit: int = 20) -> int:
    """Polls every due hold once and retries due withdrawals. Returns how many rows it
    looked at, so a caller can go again at once when there may be more."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "UPDATE approvals p SET next_poll_at = clock_timestamp() + %s * interval '1 second'"
            " FROM runs r WHERE r.id = p.run_id AND p.id IN ("
            "  SELECT id FROM approvals WHERE source = 'conduit' AND decision = 'pending'"
            "  AND next_poll_at <= clock_timestamp() ORDER BY next_poll_at LIMIT %s"
            "  FOR UPDATE SKIP LOCKED)" + POLL_COLUMNS,
            (CLAIM_SECONDS, limit),
        )
        rows = await cur.fetchall()
    await _bounded(rows, lambda row: _poll_one(pool, hub, row), "polling Conduit call")
    return len(rows) + await withdraw_due(pool, hub, limit=limit)


async def _bounded(rows: list[dict[str, Any]], work: Any, what: str) -> None:
    gate = asyncio.Semaphore(POLL_CONCURRENCY)

    async def one(row: dict[str, Any]) -> None:
        async with gate:
            try:
                await work(row)
            except Exception:
                log.exception("%s %s failed", what, row.get("external_call_id"))

    await asyncio.gather(*(one(row) for row in rows))


async def _poll_one(pool: DbPool, hub: ConduitHub, row: dict[str, Any]) -> None:
    now = datetime.now(UTC)
    connection: Connection | None = None
    try:
        connection = await hub.connection(pool, row["project_id"], row["agent_id"])
        if connection is None:
            raise ConduitUnavailable("conduit_not_connected", "Conduit was disconnected.")
        async with asyncio.timeout(CALL_TIMEOUT_SECONDS):
            status = await hub.client.call_status(
                connection,
                row["external_call_id"],
                trace_id=row["run_id"],
                timeout=CALL_TIMEOUT_SECONDS,
            )
    except (ConduitUnavailable, TimeoutError) as exc:
        if isinstance(exc, ConduitUnavailable) and connection is not None:
            await hub.note(pool, connection, exc)
        code = exc.code if isinstance(exc, ConduitUnavailable) else "conduit_timeout"
        if now > row["expires_at"] + GRACE:
            await _resolve(
                pool,
                row,
                "expired",
                _rejected("expired", f"Conduit could not confirm a decision ({code})."),
                ok=False,
            )
        else:
            await _reschedule(pool, row, _backoff(row))
        return
    await hub.note(pool, connection, None)

    state = status.get("status")
    if state == "approved" and status.get("executed"):
        error = status.get("error")
        if error:
            result: dict[str, Any] = {
                "error": "ERROR",
                "message": str(status.get("error_detail") or error)[:500],
                "source": "conduit",
            }
            if error == "REVOKED":
                result["error"] = "REVOKED"
        else:
            value = status.get("result")
            result = value if isinstance(value, dict) else {"value": value}
        await _resolve(pool, row, "approved", result, ok=not error)
    elif state in ("approved", "executing"):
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
    elif state == "execution_unknown":
        await _resolve(
            pool,
            row,
            "approved",
            {
                "error": "conduit_execution_unknown",
                "message": "Conduit approved this call but stopped before recording what it"
                " did. Check the account before trying again.",
                "source": "conduit",
            },
            ok=False,
        )
    elif state in ("rejected", "expired", "withdrawn"):
        await _resolve(pool, row, state, _rejected(state, status.get("reason")), ok=False)
    elif now > row["expires_at"] + GRACE:
        await _resolve(pool, row, "expired", _rejected("expired", None), ok=False)
    else:
        await _reschedule(pool, row, _backoff(row))


def _rejected(state: str, reason: Any) -> dict[str, Any]:
    message = {
        "rejected": "A reviewer in Conduit rejected this call. Do not retry it.",
        "withdrawn": "This call was withdrawn in Conduit and did not run. Do not retry it.",
    }.get(state, "Nobody approved this call in Conduit before it expired. Do not retry it.")
    out: dict[str, Any] = {"error": "REJECTED", "status": state, "message": message}
    if reason:
        out["reason"] = str(reason)[:300]
    out["source"] = "conduit"
    return out


def _backoff(row: dict[str, Any]) -> int:
    seconds = min((row["poll_interval_s"] or FIRST_POLL_SECONDS) * 2, MAX_POLL_SECONDS)
    watched = row.get("watched_until")
    if watched is not None and watched > datetime.now(UTC):
        seconds = min(seconds, WATCHED_POLL_SECONDS)
    return seconds


async def _reschedule(
    pool: DbPool, row: dict[str, Any], seconds: int, *, approved_since: datetime | None = None
) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE approvals SET next_poll_at = clock_timestamp() + %s * interval '1 second',"
            " poll_interval_s = %s, approved_unexecuted_since = %s,"
            " last_polled_at = clock_timestamp()"
            " WHERE id = %s AND decision = 'pending'",
            (seconds, seconds, approved_since, row["id"]),
        )


async def _resolve(
    pool: DbPool | None,
    row: dict[str, Any],
    decision: str,
    result: dict[str, Any],
    *,
    ok: bool,
    decided_by: str = "conduit",
    conn: DbConn | None = None,
) -> bool:
    """Writes the outcome where the resumed run will replay it, then re-queues the job.
    False if the hold was no longer pending (cancelled in Tracebase meanwhile)."""
    if conn is None:
        assert pool is not None
        async with pool.connection() as own, own.transaction():
            return await _resolve(
                pool, row, decision, result, ok=ok, decided_by=decided_by, conn=own
            )
    cur = await conn.execute(
        "UPDATE approvals SET decision = %s, decided_by = %s, decided_at = now(),"
        " next_poll_at = NULL, last_polled_at = clock_timestamp()"
        " WHERE id = %s AND decision = 'pending'",
        (decision, decided_by, row["id"]),
    )
    if cur.rowcount != 1:
        return False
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
    return True


# ---------------------------------------------------------------- fast resume


async def refresh(
    pool: DbPool, hub: ConduitHub, run_id: str, project: str, *, poll: bool
) -> dict[str, Any]:
    """Someone is looking at the run: keep its hold polled at least every 15 s for a
    while, and with `poll`, ask Conduit right now (at most every 2 s per hold).
    Returns where the hold stands afterwards."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "UPDATE approvals p SET watched_until = clock_timestamp() + %s * interval '1 second',"
            " next_poll_at = least(p.next_poll_at, clock_timestamp() + %s * interval '1 second')"
            " FROM runs r WHERE r.id = p.run_id AND p.run_id = %s AND r.project_id = %s"
            " AND p.source = 'conduit' AND p.decision = 'pending'"
            " RETURNING p.id, p.last_polled_at",
            (WATCH_SECONDS, WATCHED_POLL_SECONDS, run_id, project),
        )
        held = await cur.fetchone()
    polled = False
    if held is not None and poll:
        async with pool.connection() as conn:
            cur = await conn.execute(
                "UPDATE approvals p SET next_poll_at = clock_timestamp() + %s * interval '1 second'"
                " FROM runs r WHERE r.id = p.run_id AND p.id = %s AND p.decision = 'pending'"
                " AND (p.last_polled_at IS NULL"
                "  OR p.last_polled_at < clock_timestamp() - %s * interval '1 second')"
                + POLL_COLUMNS,
                (CLAIM_SECONDS, held["id"], MIN_REFRESH_SECONDS),
            )
            row = await cur.fetchone()
        if row is not None:
            polled = True
            try:
                await _poll_one(pool, hub, row)
            except Exception:
                log.exception("refreshing Conduit call %s failed", row["external_call_id"])
                await _reschedule(pool, row, FIRST_POLL_SECONDS)
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT p.decision, p.last_polled_at, r.status AS run_status FROM runs r"
            " LEFT JOIN approvals p ON p.run_id = r.id AND p.source = 'conduit'"
            " WHERE r.id = %s AND r.project_id = %s ORDER BY p.requested_at DESC NULLS LAST"
            " LIMIT 1",
            (run_id, project),
        )
        now = await cur.fetchone()
    return {
        "held": held is not None,
        "polled": polled,
        "decision": now["decision"] if now else None,
        "run_status": now["run_status"] if now else None,
        "checked_at": now["last_polled_at"] if now else None,
    }


# ---------------------------------------------------------------- withdraw


WITHDRAW_COLUMNS = (
    " RETURNING p.id, p.run_id, p.external_call_id, p.expires_at, p.withdraw_attempts,"
    " r.project_id, r.agent_id"
)


async def withdraw(pool: DbPool, hub: ConduitHub, run_id: str) -> int:
    """Asks Conduit to withdraw the held calls of a run that was just cancelled here.
    Best effort: a failure leaves withdraw_state pending for the poller to retry.
    Returns how many holds it tried."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "UPDATE approvals p SET withdraw_state = 'pending',"
            " next_withdraw_at = clock_timestamp() + %s * interval '1 second'"
            " FROM runs r WHERE r.id = p.run_id AND p.run_id = %s AND p.source = 'conduit'"
            " AND p.decision = 'cancelled' AND (p.withdraw_state IS NULL"
            "  OR (p.withdraw_state = 'pending' AND p.next_withdraw_at <= clock_timestamp()))"
            + WITHDRAW_COLUMNS,
            (CLAIM_SECONDS, run_id),
        )
        rows = await cur.fetchall()
    for row in rows:
        await _withdraw_one(pool, hub, row)
    return len(rows)


async def withdraw_best_effort(
    pool: DbPool, hub: ConduitHub | None, run_id: str, *, timeout: float = 5.0
) -> None:
    """`withdraw` for a cancel path: bounded in time and never raising. What it didn't
    finish stays pending for the poller."""
    if hub is None:
        return
    try:
        async with asyncio.timeout(timeout):
            await withdraw(pool, hub, run_id)
    except Exception:
        log.exception("withdrawing the Conduit hold of run %s failed", run_id)


async def withdraw_due(pool: DbPool, hub: ConduitHub, *, limit: int = 20) -> int:
    """Retries withdrawals that are due, and picks up a cancel whose withdrawal never
    started (the server stopped between the cancel and the call)."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "UPDATE approvals p SET withdraw_state = 'pending',"
            " next_withdraw_at = clock_timestamp() + %s * interval '1 second'"
            " FROM runs r WHERE r.id = p.run_id AND p.id IN ("
            "  SELECT id FROM approvals WHERE source = 'conduit' AND decision = 'cancelled'"
            "  AND ((withdraw_state = 'pending' AND next_withdraw_at <= clock_timestamp())"
            "   OR (withdraw_state IS NULL AND expires_at > clock_timestamp()"
            "    AND decided_at < clock_timestamp() - interval '30 seconds'))"
            "  ORDER BY next_withdraw_at NULLS FIRST LIMIT %s FOR UPDATE SKIP LOCKED)"
            + WITHDRAW_COLUMNS,
            (CLAIM_SECONDS, limit),
        )
        rows = await cur.fetchall()
    await _bounded(rows, lambda row: _withdraw_one(pool, hub, row), "withdrawing Conduit call")
    return len(rows)


def withdraw_reason(run_id: str) -> str:
    return f"Tracebase run {run_id} was cancelled"


async def _withdraw_one(
    pool: DbPool,
    hub: ConduitHub,
    row: dict[str, Any],
    connection: Connection | None = None,
    *,
    retry: bool = True,
) -> str:
    """One withdraw_call. Returns the new withdraw_state."""
    try:
        if connection is None:
            connection = await hub.connection(pool, row["project_id"], row["agent_id"])
        if connection is None:
            return await _withdrawn(
                pool,
                row,
                "failed",
                "Conduit was disconnected before the call could be withdrawn. If it is still"
                " waiting there, reject it in Conduit.",
            )
        async with asyncio.timeout(CALL_TIMEOUT_SECONDS):
            view = await hub.client.withdraw(
                connection,
                row["external_call_id"],
                reason=withdraw_reason(row["run_id"]),
                trace_id=row["run_id"],
                timeout=CALL_TIMEOUT_SECONDS,
            )
    except (ConduitUnavailable, TimeoutError) as exc:
        if isinstance(exc, ConduitUnavailable) and exc.code.startswith("conduit_withdraw_"):
            # Conduit answered and refused: retrying won't change that.
            if exc.code == "conduit_withdraw_denied":
                why = (
                    "This Conduit can't withdraw calls (withdraw_call isn't available to the"
                    " agent). Reject the call in Conduit."
                )
            elif exc.code == "conduit_withdraw_not_found":
                why = "Conduit doesn't know this call any more."
            else:
                why = f"Conduit refused to withdraw the call: {exc.message}"
            if not exc.transient:
                return await _withdrawn(pool, row, "failed", why)
        message = exc.message if isinstance(exc, ConduitUnavailable) else "Conduit didn't answer."
        attempts = row["withdraw_attempts"] + 1
        expired = row["expires_at"] <= datetime.now(UTC)
        if not retry or expired or attempts > len(WITHDRAW_BACKOFF):
            return await _withdrawn(
                pool,
                row,
                "failed",
                ("The call has expired in Conduit." if expired else f"{message} Gave up retrying.")
                if retry
                else message,
                attempts=attempts,
            )
        return await _withdrawn(
            pool, row, "pending", message, attempts=attempts, delay=WITHDRAW_BACKOFF[attempts - 1]
        )
    state = view.get("status")
    if state == "withdrawn":
        return await _withdrawn(pool, row, "done", None)
    if state in ("rejected", "expired"):
        return await _withdrawn(pool, row, "done", f"It was already {state} in Conduit.")
    if state == "pending":  # Conduit answered but didn't withdraw it: try again shortly
        return await _withdrawn(
            pool, row, "pending", "Conduit still shows the call as waiting.", attempts=1, delay=5
        )
    return await _withdrawn(
        pool,
        row,
        "failed",
        "Conduit had already approved this call before the run was cancelled, so it may"
        " have run. Check its outcome in Conduit.",
    )


async def _withdrawn(
    pool: DbPool,
    row: dict[str, Any],
    state: str,
    detail: str | None,
    *,
    attempts: int | None = None,
    delay: int | None = None,
) -> str:
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE approvals SET withdraw_state = %s, withdraw_error = %s,"
            " withdraw_attempts = coalesce(%s, withdraw_attempts),"
            " next_withdraw_at = CASE WHEN %s::int IS NULL THEN NULL"
            "  ELSE clock_timestamp() + %s::int * interval '1 second' END"
            " WHERE id = %s",
            (state, detail, attempts, delay, delay, row["id"]),
        )
    return state


# ---------------------------------------------------------------- disconnect


def _uses(agent_id: str | None) -> tuple[LiteralString, tuple[Any, ...]]:
    """Runs whose calls go through the workspace connection, or through one agent's."""
    if agent_id is not None:
        return "r.agent_id = %s", (agent_id,)
    return (
        "NOT EXISTS (SELECT 1 FROM conduit_connections c"
        " WHERE c.project_id = r.project_id AND c.agent_id = r.agent_id)",
        (),
    )


async def held_runs(conn: DbConn, project: str, agent_id: str | None = None) -> int:
    """Runs waiting on a Conduit decision through this connection."""
    where, extra = _uses(agent_id)
    cur = await conn.execute(
        "SELECT count(DISTINCT p.run_id) AS n FROM approvals p JOIN runs r ON r.id = p.run_id"
        " WHERE r.project_id = %s AND p.source = 'conduit' AND p.decision = 'pending'"
        f" AND {where}",
        (project, *extra),
    )
    row = await cur.fetchone()
    return int(row["n"]) if row else 0


DISCONNECTED = {
    "error": "conduit_disconnected",
    "message": "Conduit was disconnected from this workspace before anyone decided on this"
    " call, so it did not run. Do not retry it.",
    "source": "conduit",
}


async def release_on_disconnect(
    conn: DbConn, project: str, user: str, agent_id: str | None = None
) -> list[dict[str, Any]]:
    """Inside the disconnect's transaction: every hold through this connection ends as
    `disconnected` and its run resumes with a tool error. Returns the holds, to be
    withdrawn in Conduit after the commit (`withdraw_released`)."""
    where, extra = _uses(agent_id)
    cur = await conn.execute(
        "SELECT p.id, p.run_id, p.step, p.call_index, p.tool, p.args, p.external_call_id,"
        " p.expires_at, p.withdraw_attempts, r.project_id, r.agent_id"
        " FROM approvals p JOIN runs r ON r.id = p.run_id"
        " WHERE r.project_id = %s AND p.source = 'conduit' AND p.decision = 'pending'"
        f" AND {where} FOR UPDATE OF p",
        (project, *extra),
    )
    rows = await cur.fetchall()
    released = []
    for row in rows:
        if await _resolve(
            None,
            row,
            "disconnected",
            DISCONNECTED,
            ok=False,
            decided_by=user,
            conn=conn,
        ):
            await conn.execute(
                # Failed until withdraw_released hears otherwise: the credentials go with
                # this transaction, so nothing can retry it later.
                "UPDATE approvals SET withdraw_state = 'failed', next_withdraw_at = NULL,"
                " withdraw_error = 'Conduit did not confirm the withdrawal before it was"
                " disconnected. If the call is still waiting there, reject it in Conduit.'"
                " WHERE id = %s",
                (row["id"],),
            )
            released.append(row)
    return released


async def withdraw_released(
    pool: DbPool, hub: ConduitHub, connection: Connection, rows: list[dict[str, Any]]
) -> None:
    """After a disconnect: withdraw its holds with the credentials it had. One try each,
    since the credentials are gone afterwards."""
    await _bounded(
        rows,
        lambda row: _withdraw_one(pool, hub, row, connection, retry=False),
        "withdrawing Conduit call after disconnect",
    )
