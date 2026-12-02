"""The Tracebase API process.

    uv run uvicorn app.server:app --port 8000

`app.main` (kit-owned, synced from ../kit) defines /healthz and /me; this module
builds the product app around them, so the kit file never needs product edits.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import agents, metrics, release, runs
from app.config import Settings, get_settings
from app.db import create_pool
from app.main import app as kit_app
from app.runtime.fake_model import FakeModelClient
from app.runtime.model import ModelClient, ModelRouter

KIT_ROUTES = {"/healthz", "/me"}


def build_models(settings: Settings) -> ModelRouter:
    clients: dict[str, ModelClient] = {"fake": FakeModelClient()}
    if settings.google_cloud_project:
        # Imported lazily: the SDK is only needed when Gemini is enabled.
        from app.runtime.gemini_model import GeminiModelClient

        clients["gemini"] = GeminiModelClient(
            settings.google_cloud_project, settings.google_cloud_location
        )
    return ModelRouter(clients)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = create_pool(settings.database_url)
        # Fail at startup, not on the first request, if Postgres is unreachable.
        await pool.open(wait=True, timeout=15)
        app.state.pool = pool
        app.state.models = build_models(settings)
        try:
            yield
        finally:
            await pool.close()

    app = FastAPI(title=settings.app_title, version="0.3.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.router.routes.extend(
        r for r in kit_app.router.routes if getattr(r, "path", None) in KIT_ROUTES
    )
    app.include_router(agents.router)
    app.include_router(runs.router)
    app.include_router(release.router)
    app.include_router(metrics.router)
    return app


app = create_app()
