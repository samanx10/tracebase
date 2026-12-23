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

Claiming never waits on anything slow. Housekeeping runs as separate background loops
next to it: approval expiry, polling Conduit for held calls, webhook delivery and the
retention sweep. A Conduit that stops answering delays only its own holds.

Each job has a deadline per claim (RUN_DEADLINE_SECONDS, EVAL_DEADLINE_SECONDS), so a
stalled provider or tool can't keep a run `running` forever. A provider hiccup
(ProviderRetry) hands the job back with a backoff instead of failing it.
"""

import asyncio
import contextlib
import logging
import os
import signal
import socket
import time
from collections.abc import Awaitable, Callable

from app import logging_setup, notify, queue, retention
from app.conduit import ConduitClient, ConduitHub
from app.conduit.holds import poll_due
from app.config import Settings, get_settings
from app.db import DbPool, new_id, worker_pool
from app.keys import KeyStore, SecretBox
from app.queue import Lease, LeaseLost
from app.runtime import agent, evals
from app.runtime.approval import ApprovalPending, expire_pending
from app.runtime.fake_model import FakeModelClient
from app.runtime.model import ClientFactory, ModelClient, ModelRouter, ProviderKey
from app.runtime.retry import ProviderRetry
from app.runtime.termination import close_eval_runs, fail_run

log = logging.getLogger(__name__)

# The longest one round of Conduit polling may take before it is abandoned; its rows
# stay claimed for a while (app/conduit/holds.py) and are polled again after that.
CONDUIT_POLL_TIMEOUT = 30.0
# Retention sweeps are cheap but needn't be frequent.
RETENTION_EVERY_SECONDS = 3600.0

# Seconds before a job that failed on an infrastructure error is tried again.
RETRY_BACKOFF = (5, 30, 120)


def provider_factories() -> dict[str, ClientFactory]:
    """Builders for the BYOK providers, from a user's key. SDKs load on first use."""

    def anthropic(key: ProviderKey) -> ModelClient:
        from app.runtime.anthropic_model import AnthropicModelClient

        return AnthropicModelClient(key.api_key)

    def openai(key: ProviderKey) -> ModelClient:
        from app.runtime.openai_model import OpenAIModelClient

        # A saved base URL may resolve elsewhere later: checked again at connect time.
        return OpenAIModelClient(
            key.api_key,
            base_url=key.base_url,
            allow_private=get_settings().model_base_url_allow_private,
        )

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
    with logging_setup.bound(job_id=lease.job_id, run_id=lease.run_id, eval_id=lease.eval_id):
        await _process(pool, models, lease)


async def _process(pool: DbPool, models: ModelRouter, lease: Lease) -> None:
    settings = get_settings()
    try:
        if lease.exhausted:
            await _give_up(pool, lease)
        elif lease.run_id:
            await _within(
                agent.execute_run(pool, models, lease.run_id, lease),
                settings.run_deadline_seconds,
                pool,
                lease,
            )
            await queue.complete(pool, lease)
        elif lease.eval_id:
            await _within(
                evals.execute_eval(pool, models, lease.eval_id, lease),
                settings.eval_deadline_seconds,
                pool,
                lease,
            )
            await queue.complete(pool, lease)
    except ApprovalPending:
        return
    except ProviderRetry as retry:
        delay = retry.delay(lease.retries)
        log.warning(
            "job %s: %s, retrying in %.0f s (retry %s)",
            lease.job_id,
            retry.code,
            delay,
            lease.retries + 1,
        )
        with contextlib.suppress(Exception):
            await queue.retry_later(
                pool, lease, f"{retry.code}: {retry.message}", delay, provider=True
            )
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


async def _within(work: Awaitable[None], seconds: float, pool: DbPool, lease: Lease) -> None:
    """Runs the job's work under its deadline; past it, the run or eval is ended."""
    deadline = asyncio.timeout(seconds)
    try:
        async with deadline:
            await work
    except TimeoutError:
        if not deadline.expired():
            raise
        await _past_deadline(pool, lease, seconds)


async def _past_deadline(pool: DbPool, lease: Lease, seconds: float) -> None:
    """The job ran past its deadline: end the run (or eval) and close what it left open."""
    log.warning("job %s ran past its %.0f s deadline", lease.job_id, seconds)
    async with queue.fenced(pool, lease) as conn:
        if lease.run_id:
            await fail_run(
                conn,
                lease.run_id,
                "run_deadline_exceeded",
                f"The run took longer than {seconds:g} s and was stopped.",
            )
            await notify.run_failed(conn, lease.run_id)
        else:
            assert lease.eval_id is not None
            message = (
                f"Evaluation interrupted by eval_deadline_exceeded: it took longer than"
                f" {seconds:g} s. Scored trials are kept; resume it to finish."
            )
            await close_eval_runs(conn, lease.eval_id, "eval_deadline_exceeded", message)
            await conn.execute(
                "UPDATE eval_runs SET status = 'error', error_message = %s, finished_at = now()"
                " WHERE id = %s AND status IN ('queued', 'running')",
                (message, lease.eval_id),
            )
            await notify.eval_finished(conn, lease.eval_id)


async def _give_up(pool: DbPool, lease: Lease) -> None:
    """Every attempt died mid-job: stop retrying, and say so on the run or eval."""
    message = f"Gave up after {lease.max_attempts} attempts: the worker kept stopping mid-run."
    async with queue.fenced(pool, lease) as conn:
        if lease.run_id:
            await fail_run(conn, lease.run_id, "retries_exhausted", message)
            await notify.run_failed(conn, lease.run_id)
        else:
            assert lease.eval_id is not None
            await close_eval_runs(conn, lease.eval_id, "retries_exhausted", message)
            await conn.execute(
                "UPDATE eval_runs SET status = 'error', error_message = %s, finished_at = now()"
                " WHERE id = %s AND status IN ('queued', 'running')",
                (message, lease.eval_id),
            )
            await notify.eval_finished(conn, lease.eval_id)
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
        project_max_running: int | None = None,
        notifier: "notify.Notifier | None" = None,
    ):
        self.pool = pool
        self.models = models
        self.concurrency = concurrency
        self.poll_seconds = poll_seconds
        self.lease_seconds = lease_seconds
        self.shutdown_grace_seconds = shutdown_grace_seconds
        self.project_max_running = project_max_running
        self.notifier = notifier
        self.owner = f"{socket.gethostname()}:{os.getpid()}:{new_id('w')}"
        self._running: set[asyncio.Task[None]] = set()
        # monotonic time of the claim loop's last pass; /readyz reads it.
        self.last_tick: float | None = None
        self.stopped = False

    @property
    def in_flight(self) -> int:
        return len(self._running)

    def alive(self, within: float) -> bool:
        """The claim loop went round within the last `within` seconds."""
        return (
            not self.stopped
            and self.last_tick is not None
            and time.monotonic() - self.last_tick <= within
        )

    async def run(self, stop: asyncio.Event) -> None:
        log.info("worker %s started (concurrency %s)", self.owner, self.concurrency)
        housekeeping = [
            asyncio.create_task(self._every(stop, "approval expiry", expire_pending)),
            asyncio.create_task(self._every(stop, "retention sweep", retention.sweep)),
        ]
        if self.models.conduit is not None:
            housekeeping.append(asyncio.create_task(self._every(stop, "conduit poll", self._poll)))
        if self.notifier is not None:
            housekeeping.append(
                asyncio.create_task(
                    self._every(stop, "webhook delivery", self.notifier.deliver_due)
                )
            )
        try:
            await self._claim_loop(stop)
        finally:
            for task in housekeeping:
                task.cancel()
            await asyncio.gather(*housekeeping, return_exceptions=True)
            await self._shutdown()
            self.stopped = True

    async def _poll(self, pool: DbPool) -> int:
        assert self.models.conduit is not None
        async with asyncio.timeout(CONDUIT_POLL_TIMEOUT):
            return await poll_due(pool, self.models.conduit)

    async def _every(
        self, stop: asyncio.Event, name: str, work: Callable[[DbPool], Awaitable[int]]
    ) -> None:
        interval = RETENTION_EVERY_SECONDS if work is retention.sweep else self.poll_seconds
        while not stop.is_set():
            try:
                done = await work(self.pool)
            except Exception:
                log.exception("%s failed", name)
                done = 0
            if done and work is not retention.sweep:
                continue  # more may be due: go again before sleeping
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), interval)

    async def _claim_loop(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            self.last_tick = time.monotonic()
            lease = None
            if len(self._running) < self.concurrency:
                try:
                    lease = await queue.claim(
                        self.pool,
                        owner=self.owner,
                        lease_seconds=self.lease_seconds,
                        project_max_running=self.project_max_running,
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


def from_settings(
    pool: DbPool,
    models: ModelRouter,
    settings: Settings,
    notifier: "notify.Notifier | None" = None,
) -> Worker:
    return Worker(
        pool,
        models,
        concurrency=settings.worker_concurrency,
        poll_seconds=settings.worker_poll_seconds,
        lease_seconds=settings.job_lease_seconds,
        shutdown_grace_seconds=settings.worker_shutdown_grace_seconds,
        project_max_running=settings.project_max_running,
        notifier=notifier,
    )


async def main() -> None:
    settings = get_settings()
    logging_setup.configure(settings.log_level, settings.log_format)
    pool = worker_pool(settings.database_url, settings)
    await pool.open(wait=True, timeout=15)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        # Not available on Windows; Ctrl+C still stops the process there.
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)
    box = SecretBox.from_settings(settings)
    notifier = notify.Notifier(box, settings) if box else None
    try:
        await from_settings(pool, build_models(settings), settings, notifier).run(stop)
    finally:
        if notifier is not None:
            await notifier.aclose()
        await pool.close()


if __name__ == "__main__":
    # psycopg's async mode needs a selector loop; see app/serve.py.
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
