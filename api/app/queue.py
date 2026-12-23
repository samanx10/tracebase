"""The Postgres job queue: enqueue, claim with a lease, fence writes, finish. See ADR-002.

A job is a row next to the run (or eval) it executes, inserted in the same transaction,
so "the run exists" and "someone will execute it" can't disagree. Workers claim with
`FOR UPDATE SKIP LOCKED`: concurrent claimers skip rows another transaction holds
instead of queueing behind it, so each job goes to exactly one claimer.

A claim is a lease, not ownership. The claimer must renew it (heartbeat) or the job
becomes claimable again and another worker resumes it. Each claim gets a fresh
`lease_token`; `fenced()` checks it inside the transaction that writes, so a worker
that lost its lease without noticing (a long GC pause, a network partition) gets
LeaseLost instead of overwriting the new owner's work.

Claims are fair across projects: a project with PROJECT_MAX_RUNNING jobs already
running is skipped, so its backlog waits behind its own work, not everyone else's.
The limit is soft (two claimers racing can each see room), which is enough to stop
one project from filling every worker.
"""

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta

from app.config import get_settings
from app.db import DbConn, DbPool, new_id


class LeaseLost(Exception):
    """This worker no longer owns the job. Stop, and write nothing more for it."""


@dataclass(frozen=True)
class Lease:
    job_id: str
    token: str
    run_id: str | None
    eval_id: str | None
    attempt: int
    max_attempts: int
    seconds: int
    is_demo: bool
    token_budget: int
    project_id: str = ""
    # Provider failures handed back so far (429, 5xx, timeouts); see retry_later().
    retries: int = 0

    @property
    def exhausted(self) -> bool:
        return self.attempt > self.max_attempts


async def enqueue(
    conn: DbConn, *, is_demo: bool, run_id: str | None = None, eval_id: str | None = None
) -> str:
    """Call inside the transaction that inserts the run or eval. The job takes the
    project of its run or eval (a trigger fills jobs.project_id), which the fair claim
    groups by."""
    job_id = new_id("job")
    await conn.execute(
        "INSERT INTO jobs (id, run_id, eval_id, is_demo, token_budget) VALUES (%s, %s, %s, %s, %s)",
        (job_id, run_id, eval_id, is_demo, get_settings().run_token_budget),
    )
    return job_id


async def claim(
    pool: DbPool, *, owner: str, lease_seconds: int, project_max_running: int | None = None
) -> Lease | None:
    """The next due job, or one whose lease expired. None when there is nothing to do.

    Oldest due first, among projects under `project_max_running` live jobs. A job whose
    lease expired is always claimable: it already counts against its project.
    """
    if project_max_running is None:
        project_max_running = get_settings().project_max_running
    async with pool.connection() as conn:
        cur = await conn.execute(
            """
            UPDATE jobs SET status = 'running', attempts = attempts + 1,
                   lease_token = %(token)s, lease_owner = %(owner)s,
                   lease_until = now() + %(lease)s
            WHERE id = (
                SELECT j.id FROM jobs j
                WHERE (j.status = 'running' AND j.lease_until < now())
                   OR (j.status = 'queued' AND j.run_after <= now()
                       AND (SELECT count(*) FROM jobs r
                            WHERE r.project_id = j.project_id AND r.status = 'running'
                              AND r.lease_until >= now()) < %(max_running)s)
                ORDER BY j.run_after, j.created_at
                LIMIT 1
                FOR UPDATE SKIP LOCKED
            )
            RETURNING id, run_id, eval_id, attempts, max_attempts, lease_token,
                      is_demo, token_budget, project_id, retries
            """,
            {
                "token": secrets.token_hex(8),
                "owner": owner,
                "lease": timedelta(seconds=lease_seconds),
                "max_running": project_max_running,
            },
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return Lease(
        job_id=row["id"],
        token=row["lease_token"],
        run_id=row["run_id"],
        eval_id=row["eval_id"],
        attempt=row["attempts"],
        max_attempts=row["max_attempts"],
        seconds=lease_seconds,
        is_demo=row["is_demo"],
        token_budget=row["token_budget"],
        project_id=row["project_id"],
        retries=row["retries"],
    )


async def _renew(conn: DbConn, lease: Lease) -> None:
    # The UPDATE row-locks the job until the caller's transaction ends, so the lease
    # can't be taken over between this check and the caller's writes.
    cur = await conn.execute(
        "UPDATE jobs SET lease_until = now() + %s"
        " WHERE id = %s AND lease_token = %s AND status = 'running'",
        (timedelta(seconds=lease.seconds), lease.job_id, lease.token),
    )
    if cur.rowcount != 1:
        raise LeaseLost(f"job {lease.job_id} lease lost")


@asynccontextmanager
async def fenced(pool: DbPool, lease: Lease) -> AsyncIterator[DbConn]:
    """A transaction that runs only while `lease` is still ours, and renews it."""
    async with pool.connection() as conn, conn.transaction():
        await _renew(conn, lease)
        yield conn


async def heartbeat(pool: DbPool, lease: Lease) -> None:
    async with fenced(pool, lease):
        pass


async def complete(pool: DbPool, lease: Lease) -> None:
    async with fenced(pool, lease) as conn:
        await conn.execute(
            "UPDATE jobs SET status = 'done', finished_at = now(),"
            " lease_token = NULL, lease_owner = NULL, lease_until = NULL WHERE id = %s",
            (lease.job_id,),
        )


async def fail(conn: DbConn, lease: Lease, error: str) -> None:
    """Call inside a fenced transaction, with the run or eval's own failure write."""
    await conn.execute(
        "UPDATE jobs SET status = 'failed', finished_at = now(), last_error = %s,"
        " lease_token = NULL, lease_owner = NULL, lease_until = NULL WHERE id = %s",
        (error[:500], lease.job_id),
    )


async def retry_later(
    pool: DbPool, lease: Lease, error: str, delay_seconds: float, *, provider: bool = False
) -> None:
    """Hand the job back after a failure, to run again after `delay_seconds`.

    An infrastructure error (the default) spends the attempt. A provider failure
    (`provider=True`: rate limit, 5xx, timeout) gives the attempt back and counts a
    retry instead, so a flaky provider can't use up the allowance for crashes.
    """
    async with fenced(pool, lease) as conn:
        await conn.execute(
            "UPDATE jobs SET status = 'queued', run_after = now() + %s, last_error = %s,"
            " attempts = CASE WHEN %s THEN greatest(attempts - 1, 0) ELSE attempts END,"
            " retries = retries + CASE WHEN %s THEN 1 ELSE 0 END,"
            " lease_token = NULL, lease_owner = NULL, lease_until = NULL WHERE id = %s",
            (
                timedelta(seconds=delay_seconds),
                error[:500],
                provider,
                provider,
                lease.job_id,
            ),
        )


async def release(pool: DbPool, lease: Lease) -> None:
    """Hand the job back on shutdown. The attempt doesn't count: nothing went wrong."""
    async with fenced(pool, lease) as conn:
        await conn.execute(
            "UPDATE jobs SET status = 'queued', run_after = now(),"
            " attempts = greatest(attempts - 1, 0),"
            " lease_token = NULL, lease_owner = NULL, lease_until = NULL WHERE id = %s",
            (lease.job_id,),
        )
