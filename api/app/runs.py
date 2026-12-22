"""Reading runs and their traces. Scoped to the caller's project."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query, status
from pydantic import BaseModel

from app.deps import CurrentScope, Pool
from app.runtime.approval import cancel_waiting

router = APIRouter(tags=["runs"])

RunId = Annotated[str, Path(pattern=r"^run_[0-9a-f]{12}$")]

RUN_SELECT = """
SELECT r.created_by, r.id, r.status, r.agent_id, a.name AS agent_name, a.slug AS agent_slug,
       r.version_id, r.eval_id, v.number AS version, v.model, r.provider, r.key_scope,
       r.input, r.output, r.error_code, r.error_message,
       r.input_tokens, r.output_tokens,
       -- JSON number for clients; the column keeps exact numeric(12,6).
       r.cost_usd::float8 AS cost_usd,
       r.created_at, r.started_at, r.finished_at,
       (EXTRACT(EPOCH FROM (r.finished_at - r.started_at)) * 1000)::bigint AS duration_ms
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
        rows = await cur.fetchall()
        for row in rows:
            del row["created_by"]
        return {"runs": rows}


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
            " decision,decided_at,decided_by,source,external_call_id AS call_id,audit_id"
            " FROM approvals WHERE run_id=%s ORDER BY step,call_index",
            (run_id,),
        )
        run["approvals"] = await cur.fetchall()
        # Where people approve held Conduit calls and read their audit rows (links only).
        cur = await conn.execute(
            "SELECT web_url FROM conduit_connections WHERE project_id=%s", (scope.project,)
        )
        link = await cur.fetchone()
        run["conduit_web_url"] = link["web_url"] if link else None
        cur = await conn.execute(
            "SELECT id FROM eval_cases WHERE agent_id=%s AND source_run_id=%s",
            (run["agent_id"], run_id),
        )
        saved = await cur.fetchone()
        run["saved_case_id"] = saved["id"] if saved else None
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
async def pending_approvals(scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            """SELECT count(*) OVER () AS total,p.id,p.run_id,p.tool,p.args,
                      p.requested_at,p.expires_at,p.source,p.external_call_id AS call_id,
                      a.name AS agent_name
               FROM approvals p JOIN runs r ON r.id=p.run_id JOIN agents a ON a.id=r.agent_id
               WHERE r.project_id=%s AND p.decision='pending' AND (NOT %s OR r.created_by=%s)
               ORDER BY p.requested_at,p.id LIMIT 100""",
            (scope.project, scope.is_demo, scope.user),
        )
        rows = await cur.fetchall()
        total = rows[0]["total"] if rows else 0
        for row in rows:
            del row["total"]
        return {"approvals": rows, "total": total}


@router.post("/runs/{run_id}/approvals/{approval_id}")
async def decide_approval(
    run_id: RunId,
    approval_id: Annotated[str, Path(pattern=r"^apr_[0-9a-f]{12}$")],
    body: Review,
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
    return {"status": "cancelled" if cancel else "queued"}
