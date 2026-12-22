import asyncio
import signal
import socket
from contextlib import nullcontext

import httpx
import uvicorn

from app import worker
from app.auth import current_principal
from app.config import Settings
from app.runtime.model import ModelRouter
from app.serve import Server
from app.server import create_app
from tests.test_durability import sql, start
from tests.test_runs_api import load_sample


def test_signal_closes_http_stream_and_releases_blocked_job(client, caller, api_db, monkeypatch):
    rid = start(client, load_sample(client)["id"])

    async def scenario():
        entered = asyncio.Event()

        class BlockedModel:
            async def generate(self, **kwargs):
                entered.set()
                await asyncio.Event().wait()
                raise AssertionError("unreachable")

        monkeypatch.setattr(
            worker,
            "build_models",
            lambda settings, keys=None: ModelRouter({"fake": BlockedModel()}),
        )
        application = create_app(
            Settings(
                database_url=api_db,
                worker_concurrency=1,
                worker_poll_seconds=0.01,
                worker_shutdown_grace_seconds=0.05,
            )
        )
        application.dependency_overrides[current_principal] = lambda: caller.principal
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = Server(
            uvicorn.Config(application, log_level="error", timeout_graceful_shutdown=1), application
        )
        # handle_exit is invoked explicitly so this test never signals the pytest process.
        monkeypatch.setattr(server, "capture_signals", nullcontext)
        serving = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(5):
                await entered.wait()
                async with (
                    httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as http,
                    http.stream("GET", f"/runs/{rid}/events") as response,
                ):
                    assert response.status_code == 200
                    lines = response.aiter_lines()
                    assert await anext(lines) == "event: progress"
                    server.handle_exit(signal.SIGTERM, None)
                    assert application.state.shutdown.is_set()
                    assert application.state.progress.closed
                    await serving
                    assert not application.state.progress.waiters
        finally:
            if not serving.done():
                server.handle_exit(signal.SIGTERM, None)
                await serving
            sock.close()

    asyncio.run(scenario())
    (job,) = sql(client, "SELECT status,attempts,lease_token FROM jobs WHERE run_id=%s", rid)
    assert job == {"status": "queued", "attempts": 0, "lease_token": None}
