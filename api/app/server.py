"""The Tracebase API process.

    uv run uvicorn app.server:app --port 8000

`app.main` (kit-owned, synced from ../kit) defines /healthz and /me; this module
builds the product app around them, so the kit file never needs product edits.
Unless WORKER_ENABLED=false, the process also runs a queue worker (app/worker.py),
on a connection pool of its own so request traffic can't starve its heartbeats.

Startup refuses a database with pending migrations (ALLOW_PENDING_MIGRATIONS=1 starts
anyway, and /readyz then answers 503 until they are applied).
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import (
    agents,
    api_tokens,
    metrics,
    migrate,
    model_keys,
    notify,
    progress,
    quotas,
    release,
    release_access,
    run_control,
    runs,
    runtime_settings,
    settings_audit,
    webhooks,
    worker,
)
from app.conduit import agent_routes as conduit_agent_routes
from app.conduit import routes as conduit_routes
from app.config import Settings, get_settings
from app.db import DbPool, create_pool, worker_pool
from app.errors import ApiError, api_error_handler
from app.keys import KeyStore, SecretBox
from app.logging_setup import RequestIdMiddleware
from app.main import app as kit_app

KIT_ROUTES = {"/healthz", "/me"}
log = logging.getLogger(__name__)


class PendingMigrations(RuntimeError):
    """The database is behind the code. The server refuses to start."""


async def pending_migrations(pool: DbPool) -> list[str]:
    """Migration files not yet applied to this database, in order."""
    files = sorted(p.stem for p in migrate.MIGRATIONS_DIR.glob("*.sql"))
    async with pool.connection() as conn:
        cur = await conn.execute("SELECT to_regclass('schema_migrations') IS NOT NULL AS ok")
        row = await cur.fetchone()
        if not (row and row["ok"]):
            return files
        cur = await conn.execute("SELECT version FROM schema_migrations")
        applied = {r["version"] for r in await cur.fetchall()}
    return [f for f in files if f not in applied]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = create_pool(settings.database_url, max_size=10, check=True, name="requests")
        # Fail at startup, not on the first request, if Postgres is unreachable.
        await pool.open(wait=True, timeout=15)
        pending = await pending_migrations(pool)
        if pending and not settings.allow_pending_migrations:
            await pool.close()
            raise PendingMigrations(
                f"The database has {len(pending)} pending migration(s): {', '.join(pending)}."
                " Run `python -m app.migrate`, or set ALLOW_PENDING_MIGRATIONS=1 to start anyway."
            )
        if pending:
            log.warning("starting with pending migrations: %s", ", ".join(pending))
        app.state.pending_migrations = pending
        app.state.pool = pool
        # Without TRACEBASE_SECRETS_KEY, keys is None: BYOK is off, fake models still run.
        box = SecretBox.from_settings(settings)
        app.state.keys = KeyStore(box) if box else None
        app.state.notifier = notify.Notifier(box, settings) if box else None
        app.state.models = worker.build_models(settings, app.state.keys)
        app.state.progress = progress.Progress()
        app.state.shutdown = asyncio.Event()
        listener = asyncio.create_task(app.state.progress.listen(settings.database_url))
        stop = app.state.shutdown
        background = None
        app.state.worker = None
        jobs_pool = None
        if settings.worker_enabled:
            jobs_pool = worker_pool(settings.database_url, settings)
            await jobs_pool.open(wait=True, timeout=15)
            embedded = worker.from_settings(
                jobs_pool, app.state.models, settings, app.state.notifier
            )
            app.state.worker = embedded
            background = asyncio.create_task(embedded.run(stop))
        try:
            yield
        finally:
            stop.set()
            app.state.progress.close()
            if background is not None:
                await background
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)
            if app.state.models.conduit is not None:
                await app.state.models.conduit.client.aclose()
            if app.state.notifier is not None:
                await app.state.notifier.aclose()
            if jobs_pool is not None:
                await jobs_pool.close()
            await pool.close()

    app = FastAPI(title=settings.app_title, version="0.4.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    app.add_middleware(RequestIdMiddleware)

    @app.get("/readyz", include_in_schema=False)
    async def readyz(request: Request) -> JSONResponse:
        return await readiness(request.app, settings)

    app.router.routes.extend(
        r for r in kit_app.router.routes if getattr(r, "path", None) in KIT_ROUTES
    )
    app.include_router(agents.router)
    app.include_router(runs.router)
    app.include_router(release.router)
    app.include_router(metrics.router)
    app.include_router(progress.router)
    app.include_router(model_keys.router)
    app.include_router(conduit_routes.router)
    app.include_router(conduit_agent_routes.router)
    app.include_router(release_access.router)
    app.include_router(settings_audit.router)
    app.include_router(api_tokens.router)
    app.include_router(run_control.router)
    app.include_router(webhooks.router)
    app.include_router(runtime_settings.router)
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(quotas.QuotaExceeded, quotas.quota_error_handler)
    return app


async def readiness(app: FastAPI, settings: Settings) -> JSONResponse:
    """Ready to take traffic: the database answers and is fully migrated, the progress
    listener is connected, and the embedded worker's claim loop is going round.
    Queue depth and the oldest due job's age are reported for dashboards."""
    checks: dict[str, Any] = {}
    ready = True
    pool: DbPool = app.state.pool
    try:
        async with asyncio.timeout(3):
            async with pool.connection() as conn:
                await conn.execute("SELECT 1")
                cur = await conn.execute(
                    "SELECT count(*) AS depth, extract(epoch FROM now() - min(run_after))"
                    "::float8 AS oldest FROM jobs WHERE status = 'queued' AND run_after <= now()"
                )
                queue = await cur.fetchone() or {}
            pending = await pending_migrations(pool)
        checks["database"] = "ok"
        checks["queue_depth"] = queue.get("depth", 0)
        checks["oldest_queued_seconds"] = round(queue.get("oldest") or 0.0, 1)
        checks["pending_migrations"] = pending
        if pending:
            ready = False
    except Exception as exc:
        checks["database"] = f"error: {type(exc).__name__}"
        ready = False
    listening = app.state.progress.ready.is_set()
    checks["listener"] = "ok" if listening else "disconnected"
    ready = ready and listening
    embedded = app.state.worker
    if embedded is None:
        checks["worker"] = "disabled"
    else:
        alive = embedded.alive(within=max(15.0, settings.worker_poll_seconds * 5))
        checks["worker"] = "ok" if alive else "stalled"
        checks["jobs_in_flight"] = embedded.in_flight
        ready = ready and alive
    checks["checked_at"] = time.time()
    return JSONResponse(
        {"status": "ready" if ready else "not_ready", "checks": checks},
        status_code=200 if ready else 503,
        headers={"Cache-Control": "no-store"},
    )


app = create_app()
