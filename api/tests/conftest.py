"""Shared fixtures: a throwaway migrated database and an API client with a stand-in caller.

Auth itself is tested in test_me.py; here `current_principal` is overridden so each
test can act as any user, project and role.
"""

import asyncio
import sys
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app import worker
from app.auth import Principal, current_principal, parse_role
from app.config import Settings, get_settings
from app.migrate import migrate
from app.server import create_app

if sys.platform == "win32":
    # psycopg's async mode can't run on Windows' default Proactor loop; the selector
    # loop works. Linux (CI, Cloud Run) is unaffected.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def _admin_url() -> str:
    return make_conninfo(get_settings().database_url, dbname="postgres")


@pytest.fixture(scope="session")
def api_db() -> Iterator[str]:
    name = f"tracebase_test_{uuid.uuid4().hex[:8]}"
    try:
        admin = psycopg.connect(_admin_url(), autocommit=True, connect_timeout=10)
    except psycopg.OperationalError as exc:
        pytest.skip(f"Postgres unreachable ({exc}). Run: docker compose up -d --wait")
    with admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    url = make_conninfo(get_settings().database_url, dbname=name)
    migrate(url)
    try:
        yield url
    finally:
        with psycopg.connect(_admin_url(), autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )


class Caller:
    """Mutable stand-in for the verified JWT principal."""

    def __init__(self) -> None:
        self.principal = Principal(sub=f"user_{uuid.uuid4().hex[:6]}", role="owner", workspace=None)

    def act_as(
        self, *, project: str | None, role: str = "owner", sub: str | None = None
    ) -> Principal:
        # The same normalisation a verified token gets ("user" is a pre-role token: member).
        self.principal = Principal(
            sub=sub or self.principal.sub, role=parse_role(role), workspace=project
        )
        return self.principal


@pytest.fixture(autouse=True)
def serial_evals(monkeypatch: pytest.MonkeyPatch) -> None:
    """Eval trials one at a time, as they were before concurrency: most tests play back
    scripted model turns in order. Concurrency has its own tests (test_run_control.py)."""
    monkeypatch.setattr(get_settings(), "eval_concurrency", 1)


@pytest.fixture
def caller() -> Caller:
    c = Caller()
    # A fresh project per test, so tests never see each other's agents or runs.
    c.act_as(project=f"prj_{uuid.uuid4().hex[:8]}")
    return c


@pytest.fixture
def client(api_db: str, caller: Caller) -> Iterator[TestClient]:
    # No embedded worker: tests run queued jobs explicitly with drain(), so they are
    # deterministic and can crash a job at an exact point.
    app = create_app(Settings(database_url=api_db, worker_enabled=False))
    app.dependency_overrides[current_principal] = lambda: caller.principal
    # Entering the context runs the lifespan: the pool opens on TestClient's event loop.
    with TestClient(app) as c:
        yield c
    # Jobs a test left queued (e.g. the demo-cap test) must not run in the next test.
    with psycopg.connect(api_db, autocommit=True) as conn:
        conn.execute("DELETE FROM jobs")


@pytest.fixture
def no_preflight(monkeypatch: pytest.MonkeyPatch) -> None:
    """Starts runs and evals without the model-key preflight (409 model_key_missing),
    for tests of what the runtime does when a key or client goes missing later."""
    from app import run_guards

    async def nothing_wrong(*_args: object) -> None:
        return None

    monkeypatch.setattr(run_guards, "model_problem", nothing_wrong)


def drain(client: TestClient) -> int:
    """Runs every due job to the end, like a worker would. Returns how many it ran."""
    assert client.portal is not None and isinstance(client.app, FastAPI)
    return client.portal.call(worker.drain, client.app.state.pool, client.app.state.models)
