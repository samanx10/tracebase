"""Stop, rerun and resume: run and eval control for people (TBE-01, TPR-04, TPR-09).

    POST /runs/{id}/cancel     queued: cancelled now. running: asked to stop; the worker
                               stops before its next model turn or tool batch.
                               waiting for approval: cancelled now, and its Conduit hold
                               withdrawn.
    POST /runs/{id}/rerun      a new run with the same input (or an edited one), on the
                               same version or on the live one.
    POST /evals/{id}/cancel    like a run; trials already scored are kept.
    POST /evals/{id}/resume    an eval that ended in error or was cancelled runs again
                               from where it stopped: scored trials are reused.

Members (and demo sessions, in their own sandbox) may do all of these: they can start
runs and evals, so they can stop them. Lookups are scoped to the caller's project and
answer 404 for anything else.

Locks are taken in one order everywhere: a run's pending approvals first (as the
review route, the expiry sweep and the Conduit hold resolver take them), then its job,
then the run or eval (the worker's order). A cancel racing a claim or a hold resolving
waits instead of deadlocking.
"""

import asyncio
import json
import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Request, status
from psycopg.types.json import Jsonb
from pydantic import BaseModel, field_validator

from app import notify
from app.conduit import holds
from app.db import DbConn, DbPool, new_id, one
from app.deps import CurrentScope, Pool, Scope
from app.queue import enqueue
from app.quotas import check_demo_cap, check_run_quota
from app.runtime.approval import cancel_waiting
from app.runtime.termination import cancel_run, close_eval_runs

router = APIRouter(tags=["run control"])
log = logging.getLogger(__name__)

RunId = Annotated[str, Path(pattern=r"^run_[0-9a-f]{12}$")]
EvalId = Annotated[str, Path(pattern=r"^evr_[0-9a-f]{12}$")]

# Longest wait for Conduit to withdraw a hold before the cancel answers anyway.
WITHDRAW_TIMEOUT = 5.0
MAX_INPUT_TEXT = 4000
MAX_INPUT_JSON = 16_384


class RerunBody(BaseModel):
    version: Literal["same", "live"] = "same"
    # Edit and run: replaces the input. Text, or a JSON object.
    input: str | dict[str, Any] | None = None

    @field_validator("input")
    @classmethod
    def bounded(cls, value: str | dict[str, Any] | None) -> str | dict[str, Any] | None:
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("input can't be empty")
            if len(value) > MAX_INPUT_TEXT:
                raise ValueError(f"input must be at most {MAX_INPUT_TEXT} characters")
        elif isinstance(value, dict) and len(json.dumps(value)) > MAX_INPUT_JSON:
            raise ValueError(f"input must be at most {MAX_INPUT_JSON} bytes of JSON")
        return value


def edited_input(original: Any, replacement: str | dict[str, Any] | None) -> Any:
    """The new run's input: the original, or the original with its input replaced,
    keeping the shape it was stored in (`ticket` for older runs, `input` for newer)."""
    if replacement is None:
        return original
    if isinstance(original, dict) and "input" in original:
        return {**original, "input": replacement}
    if isinstance(original, dict) and set(original) == {"ticket"} and isinstance(replacement, str):
        return {"ticket": replacement}
    return {"input": replacement}


def _gone(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail)


async def _run_of(conn: DbConn, scope: Scope, run_id: str) -> dict[str, Any]:
    cur = await conn.execute(
        "SELECT id, eval_id, agent_id, version_id, input, status, playground FROM runs"
        " WHERE id = %s AND project_id = %s",
        (run_id, scope.project),
    )
    run = await cur.fetchone()
    if run is None:
        raise _gone("Run")
    return run


@router.post("/runs/{run_id}/cancel")
async def cancel_run_route(
    run_id: RunId, request: Request, scope: CurrentScope, pool: Pool
) -> dict[str, str]:
    held_in_conduit = False
    async with pool.connection() as conn, conn.transaction():
        run = await _run_of(conn, scope, run_id)
        if run["eval_id"] is not None:
            raise _conflict("This run belongs to an eval. Cancel the eval instead.")
        await conn.execute(
            "SELECT id FROM approvals WHERE run_id = %s AND decision = 'pending' FOR UPDATE",
            (run_id,),
        )
        cur = await conn.execute("SELECT status FROM jobs WHERE run_id = %s FOR UPDATE", (run_id,))
        job = await cur.fetchone()
        cur = await conn.execute("SELECT status FROM runs WHERE id = %s FOR UPDATE", (run_id,))
        state = (await one(cur))["status"]
        if state in ("succeeded", "failed", "cancelled"):
            raise _conflict(f"This run already finished ({state}).")
        message = f"Cancelled by {scope.user}"
        if state == "waiting_approval":
            cur = await conn.execute(
                "UPDATE approvals SET decision = 'cancelled', decided_at = now(),"
                " decided_by = %s, next_poll_at = NULL"
                " WHERE run_id = %s AND decision = 'pending' RETURNING source",
                (scope.user, run_id),
            )
            held_in_conduit = any(r["source"] == "conduit" for r in await cur.fetchall())
            await cancel_waiting(conn, run_id, "cancelled")
            outcome = "cancelled"
        elif job is None or job["status"] != "running":
            # Nobody is executing it: queued, or handed back between attempts.
            await cancel_run(conn, run_id, message)
            if job is not None:
                await conn.execute(
                    "UPDATE jobs SET status = 'done', finished_at = now() WHERE run_id = %s",
                    (run_id,),
                )
            outcome = "cancelled"
        else:
            await conn.execute(
                "UPDATE runs SET cancel_requested_at = coalesce(cancel_requested_at, now()),"
                " cancel_requested_by = coalesce(cancel_requested_by, %s) WHERE id = %s",
                (scope.user, run_id),
            )
            outcome = "cancelling"
    if held_in_conduit:
        await withdraw_holds(request, pool, run_id)
    return {"id": run_id, "status": outcome}


async def withdraw_holds(request: Request, pool: DbPool, run_id: str) -> None:
    """Asks Conduit to withdraw the run's held call, when this deployment can (W9's
    app.conduit.holds.withdraw). Never fails the cancel: the run is already cancelled
    here, and an unwithdrawn hold expires in Conduit on its own."""
    withdraw = getattr(holds, "withdraw", None)
    hub = request.app.state.models.conduit
    if withdraw is None or hub is None:
        return
    try:
        async with asyncio.timeout(WITHDRAW_TIMEOUT):
            await withdraw(pool, hub, run_id)
    except Exception:
        log.exception("withdrawing the Conduit hold of run %s failed", run_id)


@router.post("/runs/{run_id}/rerun", status_code=status.HTTP_202_ACCEPTED)
async def rerun(run_id: RunId, body: RerunBody, scope: CurrentScope, pool: Pool) -> dict[str, str]:
    new_run = new_id("run")
    async with pool.connection() as conn, conn.transaction():
        run = await _run_of(conn, scope, run_id)
        if run["eval_id"] is not None:
            raise _conflict("Eval trial runs can't be rerun on their own. Resume the eval.")
        cur = await conn.execute(
            "SELECT * FROM agents WHERE id = %s AND project_id = %s",
            (run["agent_id"], scope.project),
        )
        agent = await cur.fetchone()
        if agent is None:
            raise _gone("Agent")
        if agent.get("archived_at") is not None:
            raise _conflict("This agent is archived. Restore it to run it again.")
        version_id = run["version_id"] if body.version == "same" else agent["live_version_id"]
        if version_id is None:
            raise _conflict("Agent has no live version")
        await check_demo_cap(conn, scope, "run")
        await check_run_quota(conn, scope, "run")
        # A rerun of a try stays a try; a rerun on live is traffic.
        playground = bool(run["playground"]) and version_id != agent["live_version_id"]
        await conn.execute(
            "INSERT INTO runs (id, project_id, agent_id, version_id, input, created_by,"
            " playground) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (
                new_run,
                scope.project,
                run["agent_id"],
                version_id,
                Jsonb(edited_input(run["input"], body.input)),
                scope.user,
                playground,
            ),
        )
        await enqueue(conn, is_demo=scope.is_demo, run_id=new_run)
    return {"id": new_run, "status": "queued", "version_id": version_id, "rerun_of": run_id}


async def _eval_of(conn: DbConn, scope: Scope, eval_id: str) -> None:
    cur = await conn.execute(
        "SELECT 1 FROM eval_runs WHERE id = %s AND project_id = %s", (eval_id, scope.project)
    )
    if await cur.fetchone() is None:
        raise _gone("Eval")


@router.post("/evals/{eval_id}/cancel")
async def cancel_eval(eval_id: EvalId, scope: CurrentScope, pool: Pool) -> dict[str, str]:
    async with pool.connection() as conn, conn.transaction():
        await _eval_of(conn, scope, eval_id)
        cur = await conn.execute(
            "SELECT status FROM jobs WHERE eval_id = %s FOR UPDATE", (eval_id,)
        )
        job = await cur.fetchone()
        cur = await conn.execute(
            "SELECT status FROM eval_runs WHERE id = %s FOR UPDATE", (eval_id,)
        )
        state = (await one(cur))["status"]
        if state not in ("queued", "running"):
            raise _conflict(f"This eval already finished ({state}).")
        if job is None or job["status"] != "running":
            message = f"Cancelled by {scope.user}"
            await close_eval_runs(conn, eval_id, "cancelled", message, cancelled=True)
            await conn.execute(
                "UPDATE eval_runs SET status = 'cancelled', finished_at = now(),"
                " cancel_requested_at = coalesce(cancel_requested_at, now()),"
                " cancel_requested_by = coalesce(cancel_requested_by, %s) WHERE id = %s",
                (scope.user, eval_id),
            )
            if job is not None:
                await conn.execute(
                    "UPDATE jobs SET status = 'done', finished_at = now() WHERE eval_id = %s",
                    (eval_id,),
                )
            await notify.eval_finished(conn, eval_id)
            return {"id": eval_id, "status": "cancelled"}
        await conn.execute(
            "UPDATE eval_runs SET cancel_requested_at = coalesce(cancel_requested_at, now()),"
            " cancel_requested_by = coalesce(cancel_requested_by, %s) WHERE id = %s",
            (scope.user, eval_id),
        )
    return {"id": eval_id, "status": "cancelling"}


@router.post("/evals/{eval_id}/resume", status_code=status.HTTP_202_ACCEPTED)
async def resume_eval(eval_id: EvalId, scope: CurrentScope, pool: Pool) -> dict[str, str]:
    async with pool.connection() as conn, conn.transaction():
        await _eval_of(conn, scope, eval_id)
        cur = await conn.execute(
            "SELECT status FROM jobs WHERE eval_id = %s FOR UPDATE", (eval_id,)
        )
        job = await cur.fetchone()
        cur = await conn.execute(
            "SELECT status FROM eval_runs WHERE id = %s FOR UPDATE", (eval_id,)
        )
        state = (await one(cur))["status"]
        if state not in ("error", "cancelled"):
            raise _conflict(
                "Only an eval that stopped with an error or was cancelled can be resumed."
            )
        if job is not None and job["status"] not in ("done", "failed"):
            raise _conflict("This eval is still being stopped. Try again in a moment.")
        await check_run_quota(conn, scope, "eval")
        await conn.execute(
            "UPDATE eval_runs SET status = 'queued', error_message = NULL, finished_at = NULL,"
            " cancel_requested_at = NULL, cancel_requested_by = NULL, resumes = resumes + 1"
            " WHERE id = %s",
            (eval_id,),
        )
        if job is None:
            await enqueue(conn, is_demo=scope.is_demo, eval_id=eval_id)
        else:
            await conn.execute(
                "UPDATE jobs SET status = 'queued', attempts = 0, retries = 0, run_after = now(),"
                " finished_at = NULL, last_error = NULL WHERE eval_id = %s",
                (eval_id,),
            )
    return {"id": eval_id, "status": "queued"}
