"""The Tracebase API process.

    uv run uvicorn app.server:app --port 8000

`app.main` (kit-owned, synced from ../kit) defines /healthz and /me; this module
builds the product app around them, so the kit file never needs product edits.
Unless WORKER_ENABLED=false, the process also runs a queue worker (app/worker.py).
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import agents, metrics, model_keys, progress, release, runs, worker
from app.conduit import routes as conduit_routes
from app.config import Settings, get_settings
from app.db import create_pool
from app.keys import KeyStore, SecretBox
from app.main import app as kit_app

KIT_ROUTES = {"/healthz", "/me"}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Room for the worker's jobs on top of request traffic.
        pool = create_pool(settings.database_url, max_size=10 + settings.worker_concurrency * 2)
        # Fail at startup, not on the first request, if Postgres is unreachable.
        await pool.open(wait=True, timeout=15)
        app.state.pool = pool
        # Without TRACEBASE_SECRETS_KEY, keys is None: BYOK is off, fake models still run.
        box = SecretBox.from_settings(settings)
        app.state.keys = KeyStore(box) if box else None
        app.state.models = worker.build_models(settings, app.state.keys)
        app.state.progress = progress.Progress()
        app.state.shutdown = asyncio.Event()
        listener = asyncio.create_task(app.state.progress.listen(settings.database_url))
        stop = app.state.shutdown
        background = None
        if settings.worker_enabled:
            embedded = worker.from_settings(pool, app.state.models, settings)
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
            await pool.close()

    app = FastAPI(title=settings.app_title, version="0.4.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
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
    app.add_exception_handler(model_keys.ApiError, model_keys.api_error_handler)
    return app


app = create_app()
