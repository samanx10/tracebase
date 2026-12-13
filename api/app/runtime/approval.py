"""Park a job before starting a high-risk call. Only its exact checkpoint may resume."""

from psycopg.types.json import Jsonb

from app.db import DbPool, new_id
from app.queue import Lease, fenced
from app.runtime import checkpoint
from app.runtime.model import ToolCall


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

        # Earlier calls in a multi-call turn may already have returned.
        await checkpoint.save(conn, run_id, cp)
        await conn.execute(
            "INSERT INTO approvals (id,run_id,step,call_index,tool,args)"
            " VALUES (%s,%s,%s,%s,%s,%s)",
            (new_id("apr"), run_id, cp.step, index, call.name, Jsonb(call.args)),
        )
        await conn.execute(
            """UPDATE runs SET status='waiting_approval',
            (input_tokens,output_tokens,cost_usd) = (
                SELECT coalesce(sum(input_tokens),0),coalesce(sum(output_tokens),0),
                       CASE WHEN bool_and(cost_usd IS NOT NULL) THEN sum(cost_usd) END
                FROM spans WHERE run_id=%s AND kind='llm' AND status='ok'
            ) WHERE id=%s""",
            (run_id, run_id),
        )
        # Waiting for a human doesn't consume the job's retry allowance.
        await conn.execute(
            "UPDATE jobs SET status='waiting_approval', attempts=attempts-1,"
            " lease_token=NULL, lease_owner=NULL, lease_until=NULL WHERE id=%s",
            (lease.job_id,),
        )
    raise ApprovalPending
