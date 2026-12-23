"""Per-project limits on starting runs and evals (contract K6).

    await check_run_quota(conn, scope, "run")   # inside the transaction that inserts it

Two limits, both per project:

- a backlog cap: queued plus running jobs may not exceed PROJECT_MAX_QUEUED (or the
  project's `max_queued_jobs` setting). A project can't fill the shared queue.
- a token bucket on creation: RUN_RATE_BURST starts at once, refilled at
  RUN_RATE_PER_MINUTE. Runs and evals have separate buckets.

Over either limit the request gets 429 `quota_exceeded` with a Retry-After. Demo
sessions also keep their fixed caps (check_demo_cap). Both checks lock per project for
the rest of the transaction, so concurrent requests can't both slip under a limit.
"""

from typing import Literal

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import DbConn, one
from app.deps import Scope
from app.errors import ApiError

Kind = Literal["run", "eval"]


class QuotaExceeded(ApiError):
    def __init__(self, message: str, retry_after: float):
        super().__init__(status.HTTP_429_TOO_MANY_REQUESTS, "quota_exceeded", message)
        self.retry_after = max(1, round(retry_after))
        self.headers = {"Retry-After": str(self.retry_after)}


async def quota_error_handler(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, QuotaExceeded)
    return JSONResponse(
        {"detail": exc.message, "code": exc.code, "retry_after": exc.retry_after},
        status_code=exc.status_code,
        headers=exc.headers,
    )


async def check_run_quota(conn: DbConn, scope: Scope, kind: Kind) -> None:
    """Raises QuotaExceeded (429, code quota_exceeded, Retry-After) when the project may
    not start another `kind` now. Takes one bucket token when it may."""
    settings = get_settings()
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 1))", (f"quota:{scope.project}",)
    )
    cur = await conn.execute(
        "SELECT (SELECT max_queued_jobs FROM project_settings WHERE project_id = %s) AS cap,"
        " (SELECT count(*) FROM jobs WHERE project_id = %s"
        "  AND status IN ('queued', 'running')) AS backlog",
        (scope.project, scope.project),
    )
    row = await one(cur)
    cap = row["cap"] or settings.project_max_queued
    if row["backlog"] >= cap:
        raise QuotaExceeded(
            f"This workspace already has {row['backlog']} runs and evals waiting or running"
            f" (the limit is {cap}). Wait for some to finish, or cancel ones you don't need.",
            retry_after=30,
        )
    rate = settings.run_rate_per_minute / 60.0  # tokens per second
    burst = float(settings.run_rate_burst)
    # Refill since the last take, cap at the burst, take one if there is one.
    cur = await conn.execute(
        """
        INSERT INTO project_rate_buckets AS b (project_id, kind, tokens, updated_at)
        VALUES (%(project)s, %(kind)s, %(burst)s - 1, clock_timestamp())
        ON CONFLICT (project_id, kind) DO UPDATE SET
            tokens = least(%(burst)s, b.tokens + extract(epoch FROM clock_timestamp()
                     - b.updated_at) * %(rate)s) - 1,
            updated_at = clock_timestamp()
        WHERE least(%(burst)s, b.tokens + extract(epoch FROM clock_timestamp()
              - b.updated_at) * %(rate)s) >= 1
        RETURNING tokens
        """,
        {"project": scope.project, "kind": kind, "burst": burst, "rate": rate},
    )
    if await cur.fetchone() is None:
        cur = await conn.execute(
            "SELECT least(%s, tokens + extract(epoch FROM clock_timestamp() - updated_at) * %s)"
            " AS tokens FROM project_rate_buckets WHERE project_id = %s AND kind = %s",
            (burst, rate, scope.project, kind),
        )
        tokens = (await one(cur))["tokens"]
        noun = "runs" if kind == "run" else "evals"
        raise QuotaExceeded(
            f"Too many {noun} started in a short time. Try again in a moment.",
            retry_after=(1 - tokens) / rate,
        )


async def check_demo_cap(conn: DbConn, scope: Scope, kind: Kind) -> None:
    """Demo sessions' fixed allowance (DEMO_RUN_LIMIT runs, DEMO_EVAL_LIMIT evals)."""
    if not scope.is_demo:
        return
    settings = get_settings()
    # Serialize the count and insert even across different agents.
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (scope.user,))
    if kind == "run":
        limit = settings.demo_run_limit
        cur = await conn.execute(
            "SELECT count(*) AS n FROM runs WHERE created_by = %s AND eval_id IS NULL",
            (scope.user,),
        )
    else:
        limit = settings.demo_eval_limit
        cur = await conn.execute(
            "SELECT count(*) AS n FROM eval_runs WHERE created_by = %s", (scope.user,)
        )
    if (await one(cur))["n"] >= limit:
        noun = "runs" if kind == "run" else "evals"
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "demo_limit",
            f"Demo sessions are limited to {limit} {noun}. Sign in to keep going.",
        )
