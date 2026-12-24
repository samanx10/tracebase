"""Operating the API: readiness, the migration check at startup, logs with correlation
ids, request ids, stream lifetimes and limits, pool settings, and retention."""

import asyncio
import io
import json
import logging
import shutil
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import cast

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import logging_setup, migrate, progress, retention
from app.auth import current_principal
from app.config import Settings, get_settings
from app.server import PendingMigrations, create_app
from tests.conftest import drain
from tests.test_durability import sql, start
from tests.test_release_api import setup


def test_readyz_reports_the_database_queue_and_listener(client):
    start(client, setup(client)["id"])
    sql(client, "UPDATE jobs SET run_after = now() - interval '5 seconds'")
    client.portal.call(lambda: asyncio.wait_for(client.app.state.progress.ready.wait(), 2))
    res = client.get("/readyz")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "ready"
    checks = body["checks"]
    assert checks["database"] == "ok" and checks["listener"] == "ok"
    assert checks["worker"] == "disabled" and checks["pending_migrations"] == []
    assert checks["queue_depth"] == 1 and checks["oldest_queued_seconds"] >= 5


@pytest.fixture
def extra_migration(tmp_path, monkeypatch):
    for path in migrate.MIGRATIONS_DIR.glob("*.sql"):
        shutil.copy(path, tmp_path / path.name)
    (tmp_path / "999_future.sql").write_text("SELECT 1;")
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", tmp_path)


def test_startup_refuses_pending_migrations(api_db, extra_migration):
    app = create_app(Settings(database_url=api_db, worker_enabled=False))
    with pytest.raises(PendingMigrations, match="999_future"), TestClient(app):
        pass


def test_pending_migrations_can_be_allowed_and_readyz_says_not_ready(
    api_db, caller, extra_migration
):
    app = create_app(
        Settings(database_url=api_db, worker_enabled=False, allow_pending_migrations=True)
    )
    app.dependency_overrides[current_principal] = lambda: caller.principal
    with TestClient(app) as c:
        res = c.get("/readyz")
        assert res.status_code == 503
        assert res.json()["checks"]["pending_migrations"] == ["999_future"]


def test_readyz_fails_when_the_embedded_worker_stalls(api_db):
    # A long poll, so the claim loop can't tick again and undo the stall set up below.
    app = create_app(Settings(database_url=api_db, worker_poll_seconds=60))
    with TestClient(app) as c:
        assert c.portal is not None
        c.portal.call(lambda: asyncio.wait_for(app.state.progress.ready.wait(), 2))
        assert c.get("/readyz").json()["checks"]["worker"] == "ok"
        app.state.worker.last_tick -= 600  # past five missed polls
        res = c.get("/readyz")
        assert res.status_code == 503 and res.json()["checks"]["worker"] == "stalled"


def test_the_worker_has_its_own_checked_pool(api_db):
    app = create_app(Settings(database_url=api_db, worker_poll_seconds=0.05))
    with TestClient(app):
        jobs = app.state.worker.pool
        assert jobs is not app.state.pool
        assert jobs.timeout == get_settings().worker_pool_timeout_seconds
        assert jobs._check is not None  # connections are checked before use


def test_a_lease_shorter_than_three_pool_timeouts_is_refused():
    with pytest.raises(ValidationError, match="JOB_LEASE_SECONDS"):
        Settings(job_lease_seconds=10, worker_pool_timeout_seconds=5)
    Settings(job_lease_seconds=15, worker_pool_timeout_seconds=5)


# ---------------------------------------------------------------- logs and request ids


def capture(fmt: str) -> tuple[logging.Handler, io.StringIO]:
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(
        logging_setup.JsonFormatter() if fmt == "json" else logging_setup.TextFormatter()
    )
    handler.addFilter(logging_setup.ContextFilter())
    return handler, buffer


def test_json_logs_carry_the_ids_of_what_was_running():
    handler, buffer = capture("json")
    log = logging.getLogger("tests.ops")
    log.addHandler(handler)
    log.setLevel("INFO")
    try:
        with logging_setup.bound(job_id="job_1", run_id="run_1"):
            log.info("step %s", 3, extra={"tool": "search"})
        try:
            raise ValueError("boom")
        except ValueError:
            log.exception("failed")
    finally:
        log.removeHandler(handler)
    first, second = (json.loads(line) for line in buffer.getvalue().splitlines())
    assert first["message"] == "step 3" and first["level"] == "INFO"
    assert first["job_id"] == "job_1" and first["run_id"] == "run_1"
    assert first["tool"] == "search" and "request_id" not in first
    assert "job_id" not in second and "ValueError: boom" in second["exc"]


def test_text_logs_show_ids_inline():
    handler, buffer = capture("text")
    log = logging.getLogger("tests.ops.text")
    log.addHandler(handler)
    log.setLevel("INFO")
    try:
        with logging_setup.bound(request_id="req_9"):
            log.info("hello")
    finally:
        log.removeHandler(handler)
    assert "[request_id=req_9] hello" in buffer.getvalue()


def test_configure_is_idempotent():
    root = logging.getLogger()
    before = list(root.handlers)
    level = root.level
    try:
        logging_setup.configure("WARNING", "json")
        logging_setup.configure("INFO", "text")
        ours = [h for h in root.handlers if h.get_name() == "tracebase"]
        assert len(ours) == 1 and isinstance(ours[0].formatter, logging_setup.TextFormatter)
    finally:
        for handler in list(root.handlers):
            if handler not in before:
                root.removeHandler(handler)
        root.setLevel(level)


def test_request_ids_are_echoed_or_generated(client):
    given = client.get("/healthz", headers={"X-Request-ID": "abc-123"})
    assert given.headers["x-request-id"] == "abc-123"
    made = client.get("/healthz", headers={"X-Request-ID": "bad id with spaces"})
    assert made.headers["x-request-id"] != "bad id with spaces"
    assert len(made.headers["x-request-id"]) == 16


def test_worker_logs_name_the_job(client, caplog):
    rid = start(client, setup(client)["id"])
    seen = []

    class Spy(logging.Handler):
        def emit(self, record):
            seen.append((getattr(record, "run_id", None), getattr(record, "job_id", None)))

    spy = Spy()
    spy.addFilter(logging_setup.ContextFilter())
    logger = logging.getLogger("app.runtime.agent")
    logger.addHandler(spy)
    try:
        from app.runtime import agent

        async def noisy(*args, **kwargs):
            agent.log.warning("inside the run")

        original = agent.execute_run
        agent.execute_run = noisy  # type: ignore[assignment]
        try:
            drain(client)
        finally:
            agent.execute_run = original
    finally:
        logger.removeHandler(spy)
    assert seen and seen[0][0] == rid and seen[0][1].startswith("job_")


# ---------------------------------------------------------------- live progress streams


def test_streams_end_with_reauth_after_their_lifetime(client, caller, monkeypatch):
    monkeypatch.setattr(get_settings(), "sse_max_lifetime_seconds", 0.2)
    rid = start(client, setup(client)["id"])
    state = client.app.state

    async def scenario():
        response = await progress.stream(
            state.progress, state.pool, caller.principal.workspace, rid, progress.RUN, user="u1"
        )
        frames = []
        async with aclosing(cast(AsyncGenerator[str, None], response.body_iterator)) as events:
            async with asyncio.timeout(3):
                async for frame in events:
                    frames.append(frame)
        return frames

    frames = client.portal.call(scenario)
    assert frames[0].startswith("event: progress") and "retry: 3000" in frames[0]
    assert frames[-1].startswith("event: reauth")
    assert not state.progress.streams


def test_one_user_may_hold_a_limited_number_of_streams(client, caller, monkeypatch):
    monkeypatch.setattr(get_settings(), "sse_max_streams_per_user", 1)
    rid = start(client, setup(client)["id"])
    state = client.app.state

    async def scenario():
        first = await progress.stream(
            state.progress, state.pool, caller.principal.workspace, rid, progress.RUN, user="u2"
        )
        async with aclosing(cast(AsyncGenerator[str, None], first.body_iterator)) as events:
            await anext(events)
            try:
                await progress.stream(
                    state.progress,
                    state.pool,
                    caller.principal.workspace,
                    rid,
                    progress.RUN,
                    user="u2",
                )
            except Exception as exc:
                return exc
        return None

    refused = client.portal.call(scenario)
    assert refused is not None and getattr(refused, "code", None) == "too_many_streams"
    assert not state.progress.streams  # the first stream's slot was given back


# ---------------------------------------------------------------- retention


def test_retention_keeps_cases_and_eval_evidence(client, monkeypatch):
    from tests.test_release_api import BETTER_PROMPT, new_version

    aid = setup(client)["id"]
    old, saved, fresh = (start(client, aid) for _ in range(3))
    drain(client)
    client.post(f"/agents/{aid}/cases", json={"run_id": saved, "expected_category": "network"})
    candidate = new_version(client, aid, BETTER_PROMPT)["id"]
    client.post(f"/agents/{aid}/evals", json={"candidate_version_id": candidate})
    drain(client)
    sql(
        client,
        "UPDATE runs SET created_at = now() - interval '40 days' WHERE agent_id = %s AND id <> %s",
        aid,
        fresh,
    )
    pool = client.app.state.pool
    assert client.portal.call(retention.sweep, pool) == 0  # off by default
    monkeypatch.setattr(get_settings(), "run_retention_days", 30)
    assert client.portal.call(retention.sweep, pool) == 1
    left = {r["id"] for r in sql(client, "SELECT id FROM runs WHERE agent_id = %s", aid)}
    assert old not in left and {saved, fresh} <= left
    assert (
        sql(
            client,
            "SELECT count(*) AS n FROM runs WHERE agent_id = %s AND eval_id IS NOT NULL",
            aid,
        )[0]["n"]
        == 24
    )
