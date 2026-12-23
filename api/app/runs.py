"""Reading runs and their traces. Scoped to the caller's project.

Lists are keyset-paginated: pass a page's `next_cursor` as `before` for the next one.
A cursor is opaque (base64 of the last row's sort key), stable while rows are added,
and `total` counts every row matching the filters, whatever the page.
"""

import base64
import binascii
import json
from datetime import datetime
from typing import Annotated, Any, Literal, LiteralString

from fastapi import APIRouter, HTTPException, Path, Query, Request, status
from pydantic import BaseModel

from app.conduit import holds as conduit_holds
from app.conduit import web_url_of
from app.deps import CurrentScope, Pool
from app.runtime.approval import cancel_waiting

router = APIRouter(tags=["runs"])

RunId = Annotated[str, Path(pattern=r"^run_[0-9a-f]{12}$")]

RUN_SELECT = """
SELECT r.created_by, r.id, r.status, r.agent_id, a.name AS agent_name, a.slug AS agent_slug,
       r.version_id, r.eval_id, v.number AS version, v.model, r.provider, r.key_scope,
       r.input, r.output, r.error_code, r.error_message, r.playground,
       r.input_tokens, r.output_tokens,
       -- JSON number for clients; the column keeps exact numeric(12,6).
       r.cost_usd::float8 AS cost_usd,
       r.created_at, r.started_at, r.finished_at, r.cancel_requested_at,
       (EXTRACT(EPOCH FROM (r.finished_at - r.started_at)) * 1000)::bigint AS duration_ms
FROM runs r
JOIN agents a ON a.id = r.agent_id
JOIN agent_versions v ON v.id = r.version_id
"""


RunStatus = Literal["queued", "running", "waiting_approval", "succeeded", "failed", "cancelled"]


def encode_cursor(at: datetime, row_id: str) -> str:
    raw = json.dumps([at.isoformat(), row_id], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        at, row_id = json.loads(raw)
        return datetime.fromisoformat(at), str(row_id)
    except (binascii.Error, ValueError, TypeError) as exc:
        raise HTTPException(422, "Invalid cursor. Start again from the first page.") from exc


def _like(text: str) -> str:
    """A substring pattern with LIKE's wildcards taken literally."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("/runs")
async def list_runs(
    scope: CurrentScope,
    pool: Pool,
    agent_id: Annotated[str | None, Query(pattern=r"^agt_[0-9a-f]{12}$")] = None,
    status_: Annotated[list[RunStatus] | None, Query(alias="status")] = None,
    error_code: Annotated[str | None, Query(pattern=r"^[a-z][a-z0-9_]{0,63}$")] = None,
    version_id: Annotated[str | None, Query(pattern=r"^ver_[0-9a-f]{12}$")] = None,
    q: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    since: datetime | None = None,
    before: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    """Traffic runs, newest first. Filters combine (AND); `status` may repeat (OR).
    `q` searches the input and output text, ignoring case."""
    # Eval runs are not traffic; they're listed on their eval's page.
    where: list[LiteralString] = ["r.project_id = %s", "r.eval_id IS NULL"]
    params: list[Any] = [scope.project]
    if agent_id:
        where.append("r.agent_id = %s")
        params.append(agent_id)
    if status_:
        where.append("r.status = ANY(%s)")
        params.append(list(status_))
    if error_code:
        where.append("r.error_code = %s")
        params.append(error_code)
    if version_id:
        where.append("r.version_id = %s")
        params.append(version_id)
    if q:
        where.append("(r.input::text ILIKE %s OR coalesce(r.output::text, '') ILIKE %s)")
        params.extend([_like(q), _like(q)])
    if since:
        where.append("r.created_at >= %s")
        params.append(since)
    filters = " AND ".join(where)
    page = filters
    page_params = list(params)
    if before:
        at, row_id = decode_cursor(before)
        page += " AND (r.created_at, r.id) < (%s, %s)"
        page_params.extend([at, row_id])
    async with pool.connection() as conn:
        cur = await conn.execute(
            f"{RUN_SELECT} WHERE {page} ORDER BY r.created_at DESC, r.id DESC LIMIT %s",
            [*page_params, limit + 1],
        )
        rows = await cur.fetchall()
        cur = await conn.execute(f"SELECT count(*) AS n FROM runs r WHERE {filters}", params)
        total = (await cur.fetchone() or {"n": 0})["n"]
    more = len(rows) > limit
    rows = rows[:limit]
    for row in rows:
        del row["created_by"]
    return {
        "runs": rows,
        "total": total,
        "next_cursor": encode_cursor(rows[-1]["created_at"], rows[-1]["id"]) if more else None,
    }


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
        cur = await conn.execute(
            "SELECT id,step,call_index,tool,args,requested_at,expires_at,"
            " decision,decided_at,decided_by,source,external_call_id AS call_id,audit_id,"
            " withdraw_state,withdraw_error,last_polled_at"
            " FROM approvals WHERE run_id=%s ORDER BY step,call_index",
            (run_id,),
        )
        run["approvals"] = await cur.fetchall()
        # Where people approve held Conduit calls and read their audit rows (links only).
        # The agent's own Conduit identity if it has one, else the workspace's (W9).
        run["conduit_web_url"] = await web_url_of(conn, scope.project, run["agent_id"])
        cur = await conn.execute(
            "SELECT id FROM eval_cases WHERE agent_id=%s AND source_run_id=%s",
            (run["agent_id"], run_id),
        )
        saved = await cur.fetchone()
        run["saved_case_id"] = saved["id"] if saved else None
        # Saving a case with recordings needs a run of the live version (W6).
        cur = await conn.execute(
            "SELECT live_version_id = %s AS is_live, archived_at IS NOT NULL AS archived"
            " FROM agents WHERE id = %s",
            (run["version_id"], run["agent_id"]),
        )
        agent = await cur.fetchone()
        run["is_live_version"] = bool(agent and agent["is_live"])
        run["agent_archived"] = bool(agent and agent["archived"])
        run["can_review"] = not scope.is_demo or run["created_by"] == scope.user
        del run["created_by"]

    # Offset of each span from the run's first span: the x-position on a waterfall.
    origin = spans[0]["started_at"] if spans else None
    for span in spans:
        span["offset_ms"] = round((span["started_at"] - origin).total_seconds() * 1000)
    return {**run, "spans": spans}


class Review(BaseModel):
    decision: Literal["approved", "denied", "cancelled"]


@router.get("/approvals")
async def pending_approvals(
    scope: CurrentScope,
    pool: Pool,
    agent_id: Annotated[str | None, Query(pattern=r"^agt_[0-9a-f]{12}$")] = None,
    source: Literal["tracebase", "conduit"] | None = None,
    after: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> dict[str, Any]:
    """Pending approvals, oldest first (the next to expire on top). Pass a page's
    `next_cursor` as `after` for the next page."""
    where: list[LiteralString] = [
        "r.project_id = %s",
        "p.decision = 'pending'",
        "(NOT %s OR r.created_by = %s)",
    ]
    params: list[Any] = [scope.project, scope.is_demo, scope.user]
    if agent_id:
        where.append("r.agent_id = %s")
        params.append(agent_id)
    if source:
        where.append("p.source = %s")
        params.append(source)
    filters = " AND ".join(where)
    page, page_params = filters, list(params)
    if after:
        at, row_id = decode_cursor(after)
        page += " AND (p.requested_at, p.id) > (%s, %s)"
        page_params.extend([at, row_id])
    base = " FROM approvals p JOIN runs r ON r.id=p.run_id JOIN agents a ON a.id=r.agent_id"
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT p.id,p.run_id,p.tool,p.args,p.requested_at,p.expires_at,p.source,"
            " p.external_call_id AS call_id,a.name AS agent_name,r.agent_id"
            f"{base} WHERE {page} ORDER BY p.requested_at,p.id LIMIT %s",
            [*page_params, limit + 1],
        )
        rows = await cur.fetchall()
        cur = await conn.execute(f"SELECT count(*) AS n{base} WHERE {filters}", params)
        total = (await cur.fetchone() or {"n": 0})["n"]
    more = len(rows) > limit
    rows = rows[:limit]
    return {
        "approvals": rows,
        "total": total,
        "next_cursor": encode_cursor(rows[-1]["requested_at"], rows[-1]["id"]) if more else None,
    }


@router.post("/runs/{run_id}/approvals/{approval_id}")
async def decide_approval(
    run_id: RunId,
    approval_id: Annotated[str, Path(pattern=r"^apr_[0-9a-f]{12}$")],
    body: Review,
    request: Request,
    scope: CurrentScope,
    pool: Pool,
) -> dict[str, str]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            """SELECT p.decision, p.source
               FROM approvals p JOIN runs r ON r.id=p.run_id
               WHERE p.id=%s AND r.id=%s AND r.project_id=%s AND (NOT %s OR r.created_by=%s)
               FOR UPDATE OF p""",
            (approval_id, run_id, scope.project, scope.is_demo, scope.user),
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "Approval not found")
        if row["decision"] != "pending":
            raise HTTPException(409, "This request has already been reviewed.")
        if row["source"] == "conduit" and body.decision != "cancelled":
            # One approval, in one place: Conduit holds the call and decides it.
            raise HTTPException(409, "Approve or reject this call in Conduit.")
        # Re-read the deadline after acquiring the row lock.
        cur = await conn.execute(
            "SELECT expires_at<=clock_timestamp() AS expired FROM approvals WHERE id=%s",
            (approval_id,),
        )
        deadline = await cur.fetchone()
        assert deadline is not None
        expired = deadline["expired"]
        decision = "expired" if expired else body.decision
        await conn.execute(
            "UPDATE approvals SET decision=%s,decided_at=now(),decided_by=%s WHERE id=%s",
            (decision, "system" if expired else scope.user, approval_id),
        )
        cancel = decision in ("cancelled", "expired")
        if cancel:
            await cancel_waiting(conn, run_id, "approval_expired" if expired else "cancelled")
        else:
            cur = await conn.execute(
                "UPDATE jobs SET status='queued',run_after=now()"
                " WHERE run_id=%s AND status='waiting_approval'",
                (run_id,),
            )
            if cur.rowcount != 1:
                raise HTTPException(409, "The job is no longer waiting.")
            cur = await conn.execute(
                "UPDATE runs SET status='queued' WHERE id=%s AND status='waiting_approval'",
                (run_id,),
            )
            if cur.rowcount != 1:
                raise HTTPException(409, "The run is no longer waiting.")
    if expired:
        raise HTTPException(409, "This approval expired. Start a new run.")
    if row["source"] == "conduit" and decision == "cancelled":
        # W9: nobody may approve it in Conduit now. Never fails the cancel.
        await conduit_holds.withdraw_best_effort(pool, request.app.state.models.conduit, run_id)
    return {"status": "cancelled" if cancel else "queued"}
