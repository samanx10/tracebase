"""Executes queued runs and evals. See app/queue.py for the queue itself.

Two ways to run it, same code:

    uv run python -m app.worker      # its own process (scale workers apart from the API)

or embedded in the API process (WORKER_ENABLED=true, the default), which is how the
Cloud Run demo runs it: one service, scale to zero, no always-on worker to pay for.
Either way, any number of workers can share the queue.

A job's work runs as a task next to a heartbeat that renews its lease. If the lease is
lost, the work is cancelled. On shutdown (SIGTERM), the worker stops claiming, gives
in-flight jobs a grace period, then cancels them and hands their jobs back, so another
worker resumes them at once instead of waiting for the lease to expire.
"""

import asyncio
import contextlib
import logging
import os
import signal
import socket

from app import queue
from app.conduit import ConduitClient, ConduitHub
from app.conduit.holds import poll_due
from app.config import Settings, get_settings
from app.db import DbPool, create_pool, new_id
from app.keys import KeyStore, SecretBox
from app.queue import Lease, LeaseLost
from app.runtime import agent, evals
from app.runtime.approval import ApprovalPending, expire_pending
from app.runtime.fake_model import FakeModelClient
from app.runtime.model import ClientFactory, ModelClient, ModelRouter, ProviderKey
from app.runtime.termination import close_eval_runs, fail_run

log = logging.getLogger(__name__)

# Seconds before a job that failed on an infrastructure error is tried again.
RETRY_BACKOFF = (5, 30, 120)


def provider_factories() -> dict[str, ClientFactory]:
    """Builders for the BYOK providers, from a user's key. SDKs load on first use."""

    def anthropic(key: ProviderKey) -> ModelClient:
        from app.runtime.anthropic_model import AnthropicModelClient

        return AnthropicModelClient(key.api_key)

    def openai(key: ProviderKey) -> ModelClient:
        from app.runtime.openai_model import OpenAIModelClient

        return OpenAIModelClient(key.api_key, base_url=key.base_url)

    def gemini(key: ProviderKey) -> ModelClient:
        from app.runtime.gemini_model import GeminiModelClient

        return GeminiModelClient(api_key=key.api_key)

    return {"anthropic": anthropic, "openai": openai, "gemini": gemini}


def build_models(settings: Settings, keys: KeyStore | None = None) -> ModelRouter:
    clients: dict[str, ModelClient] = {"fake": FakeModelClient()}
    if settings.google_cloud_project:
        # Imported lazily: the SDK is only needed when Vertex AI is enabled.
        from app.runtime.gemini_model import GeminiModelClient

        clients["vertex"] = GeminiModelClient(
            project=settings.google_cloud_project, location=settings.google_cloud_location
        )
    if keys is None:
        box = SecretBox.from_settings(settings)
        keys = KeyStore(box) if box else None
    return ModelRouter(
        clients,
        factories=provider_factories(),
        keys=keys.resolve if keys else None,
        # Conduit secrets are sealed with the same box as model keys.
        conduit=ConduitHub(keys.box, ConduitClient()) if keys else None,
        byok_disabled_reason=None
        if keys
        else "Model keys are disabled on this server (TRACEBASE_SECRETS_KEY is unset)."
        " Ask the operator to set it, or use the offline fake models.",
    )


async def process(pool: DbPool, models: ModelRouter, lease: Lease) -> None:
    """Executes one claimed job to the end, or hands it back."""
    try:
        if lease.exhausted:
            await _give_up(pool, lease)
        elif lease.run_id:
            await agent.execute_run(pool, models, lease.run_id, lease)
            await queue.complete(pool, lease)
        elif lease.eval_id:
            await evals.execute_eval(pool, models, lease.eval_id, lease)
            await queue.complete(pool, lease)
    except ApprovalPending:
        return
    except LeaseLost:
        log.warning("job %s: lease lost, leaving it to its new owner", lease.job_id)
    except asyncio.CancelledError:
        with contextlib.suppress(Exception):
            await queue.release(pool, lease)
        raise
    except Exception as exc:
        # Not the agent failing (that ends the run as `failed`): the database or the
        # worker itself. The attempt counts; the job comes back after a backoff.
        log.exception("job %s failed on attempt %s", lease.job_id, lease.attempt)
        delay = RETRY_BACKOFF[min(lease.attempt, len(RETRY_BACKOFF)) - 1]
        with contextlib.suppress(Exception):
            await queue.retry_later(pool, lease, f"{type(exc).__name__}: {exc}", delay)


async def _give_up(pool: DbPool, lease: Lease) -> None:
    """Every attempt died mid-job: stop retrying, and say so on the run or eval."""
    message = f"Gave up after {lease.max_attempts} attempts: the worker kept stopping mid-run."
    async with queue.fenced(pool, lease) as conn:
        if lease.run_id:
            await fail_run(conn, lease.run_id, "retries_exhausted", message)
        else:
            assert lease.eval_id is not None
            await close_eval_runs(conn, lease.eval_id, "retries_exhausted", message)
            await conn.execute(
                "UPDATE eval_runs SET status = 'error', error_message = %s, finished_at = now()"
                " WHERE id = %s AND status IN ('queued', 'running')",
                (message, lease.eval_id),
            )
        await queue.fail(conn, lease, message)


async def _heartbeat(pool: DbPool, lease: Lease, work: asyncio.Task[None]) -> None:
    while not work.done():
        await asyncio.sleep(lease.seconds / 3)
        try:
            await queue.heartbeat(pool, lease)
        except LeaseLost:
            log.warning("job %s: lease lost during heartbeat, cancelling", lease.job_id)
            work.cancel()
            return
        except Exception:
            # A blip: keep trying. If it lasts past the lease, the job moves on without us.
            log.exception("job %s: heartbeat failed", lease.job_id)


async def drain(pool: DbPool, models: ModelRouter, *, lease_seconds: int = 30) -> int:
    """Processes due jobs one at a time until none is left. For tests and scripts."""
    count = 0
    while (
        lease := await queue.claim(pool, owner="drain", lease_seconds=lease_seconds)
    ) is not None:
        await process(pool, models, lease)
        count += 1
    return count


class Worker:
    def __init__(
        self,
        pool: DbPool,
        models: ModelRouter,
        *,
        concurrency: int,
        poll_seconds: float,
        lease_seconds: int,
        shutdown_grace_seconds: float,
    ):
        self.pool = pool
        self.models = models
        self.concurrency = concurrency
        self.poll_seconds = poll_seconds
        self.lease_seconds = lease_seconds
        self.shutdown_grace_seconds = shutdown_grace_seconds
        self.owner = f"{socket.gethostname()}:{os.getpid()}:{new_id('w')}"
        self._running: set[asyncio.Task[None]] = set()

    async def run(self, stop: asyncio.Event) -> None:
        log.info("worker %s started (concurrency %s)", self.owner, self.concurrency)
        while not stop.is_set():
            try:
                await expire_pending(self.pool)
            except Exception:
                log.exception("approval expiry failed")
            if self.models.conduit is not None:
                try:
                    await poll_due(self.pool, self.models.conduit)
                except Exception:
                    log.exception("polling Conduit holds failed")
            if stop.is_set():
                break
            lease = None
            if len(self._running) < self.concurrency:
                try:
                    lease = await queue.claim(
                        self.pool, owner=self.owner, lease_seconds=self.lease_seconds
                    )
                except Exception:
                    log.exception("claim failed")
            if lease is not None:
                if stop.is_set():
                    await queue.release(self.pool, lease)
                    break
                self._start(lease)
                continue  # there may be more due: claim again before sleeping
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self.poll_seconds)
        await self._shutdown()

    def _start(self, lease: Lease) -> None:
        async def job() -> None:
            work = asyncio.create_task(process(self.pool, self.models, lease))
            beat = asyncio.create_task(_heartbeat(self.pool, lease, work))
            try:
                await work
            finally:
                beat.cancel()

        task = asyncio.create_task(job())
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def _shutdown(self) -> None:
        if not self._running:
            return
        log.info("worker %s stopping, %s job(s) in flight", self.owner, len(self._running))
        _, pending = await asyncio.wait(self._running, timeout=self.shutdown_grace_seconds)
        for task in pending:
            task.cancel()  # process() hands the job back
        await asyncio.gather(*pending, return_exceptions=True)


def from_settings(pool: DbPool, models: ModelRouter, settings: Settings) -> Worker:
    return Worker(
        pool,
        models,
        concurrency=settings.worker_concurrency,
        poll_seconds=settings.worker_poll_seconds,
        lease_seconds=settings.job_lease_seconds,
        shutdown_grace_seconds=settings.worker_shutdown_grace_seconds,
    )


async def main() -> None:
    settings = get_settings()
    pool = create_pool(settings.database_url, max_size=settings.worker_concurrency * 2 + 2)
    await pool.open(wait=True, timeout=15)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        # Not available on Windows; Ctrl+C still stops the process there.
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)
    try:
        await from_settings(pool, build_models(settings), settings).run(stop)
    finally:
        await pool.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # psycopg's async mode needs a selector loop; see app/serve.py.
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
