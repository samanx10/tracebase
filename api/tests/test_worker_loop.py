"""The worker's loop: claims never wait on housekeeping, expiry survives a bad row, and
claims are fair across projects."""

import asyncio
import uuid

from app import queue, worker
from app.config import get_settings
from app.runtime.approval import expire_pending
from app.runtime.fake_model import FakeModelClient
from app.runtime.model import ModelRouter
from tests.conftest import drain
from tests.test_approvals import hold
from tests.test_durability import sql, start
from tests.test_release_api import setup


def test_one_inconsistent_approval_no_longer_blocks_other_expiries(client, caller):
    home = caller.principal.workspace
    _, bad, _ = hold(client)
    caller.act_as(project=f"prj_{uuid.uuid4().hex[:8]}")
    _, good, _ = hold(client)
    # The poison row: its run was already finished some other way.
    sql(client, "UPDATE jobs SET status = 'done', finished_at = now() WHERE run_id = %s", bad)
    sql(client, "UPDATE runs SET status = 'cancelled', finished_at = now() WHERE id = %s", bad)
    # The bad row expires first, so it is the first one the sweep meets.
    sql(
        client,
        "UPDATE approvals SET expires_at = now() - interval '2 seconds' WHERE run_id = %s",
        bad,
    )
    sql(
        client,
        "UPDATE approvals SET expires_at = now() - interval '1 second' WHERE run_id = %s",
        good,
    )
    assert client.portal.call(expire_pending, client.app.state.pool) >= 2
    assert client.get(f"/runs/{good}").json()["status"] == "cancelled"
    rows = sql(
        client,
        "SELECT run_id, decision FROM approvals WHERE run_id IN (%s, %s)",
        good,
        bad,
    )
    assert {r["run_id"]: r["decision"] for r in rows} == {good: "expired", bad: "expired"}
    caller.act_as(project=home)
    assert client.get(f"/runs/{bad}").json()["status"] == "cancelled"


class Blackhole:
    """A Conduit that accepts the connection and never answers."""

    def __init__(self) -> None:
        self.polled = asyncio.Event()
        self.client = self

    async def connection(self, pool, project, agent_id=None):
        return object()

    async def call_status(self, connection, call_id, **_kwargs):
        self.polled.set()
        await asyncio.Event().wait()


def test_a_blackholed_conduit_does_not_delay_claims(client, monkeypatch):
    aid = setup(client)["id"]
    done = start(client, aid)
    assert drain(client) == 1
    # A held call due for polling, on a Conduit that hangs.
    sql(
        client,
        "INSERT INTO approvals (id, run_id, step, call_index, tool, args, expires_at, source,"
        " external_call_id, next_poll_at, poll_interval_s)"
        " VALUES ('apr_blackhole01', %s, 1, 0, 'conduit__reset_password', '{}',"
        " now() + interval '1 hour', 'conduit', 'call_x', now() - interval '1 second', 5)",
        done,
    )
    rid = start(client, aid)
    conduit = Blackhole()
    models = ModelRouter({"fake": FakeModelClient()}, conduit=conduit)  # type: ignore[arg-type]
    settings = get_settings().model_copy(update={"worker_poll_seconds": 0.01})

    async def scenario() -> float:
        stop = asyncio.Event()
        instance = worker.from_settings(client.app.state.pool, models, settings)
        task = asyncio.create_task(instance.run(stop))
        started = asyncio.get_running_loop().time()
        try:
            async with asyncio.timeout(5):
                await conduit.polled.wait()
                while True:
                    async with client.app.state.pool.connection() as conn:
                        cur = await conn.execute("SELECT status FROM runs WHERE id = %s", (rid,))
                        if (await cur.fetchone())["status"] == "succeeded":
                            return asyncio.get_running_loop().time() - started
                    await asyncio.sleep(0.01)
        finally:
            stop.set()
            await task

    elapsed = client.portal.call(scenario)
    assert elapsed < 2.0  # the poll is still hanging; the run went through anyway


def test_a_project_with_a_backlog_does_not_block_another_projects_run(client, caller):
    busy = f"prj_busy_{uuid.uuid4().hex[:6]}"
    quiet = f"prj_quiet_{uuid.uuid4().hex[:6]}"
    caller.act_as(project=busy)
    aid = setup(client)["id"]
    backlog = [start(client, aid) for _ in range(5)]
    caller.act_as(project=quiet)
    single = start(client, setup(client)["id"])
    pool = client.app.state.pool

    async def claim():
        return await queue.claim(pool, owner="w", lease_seconds=30, project_max_running=2)

    first, second, third = (client.portal.call(claim) for _ in range(3))
    assert first and second and third
    # Oldest first while the busy project has room; then the quiet one's run.
    assert [first.run_id, second.run_id] == backlog[:2]
    assert third.run_id == single
    assert third.project_id == quiet
    # Nothing else may start for the busy project until one of its two finishes.
    assert client.portal.call(claim) is None
    client.portal.call(queue.complete, pool, first)
    fourth = client.portal.call(claim)
    assert fourth is not None and fourth.run_id == backlog[2]


def test_an_expired_lease_is_reclaimed_whatever_the_project_cap(client):
    rid = start(client, setup(client)["id"])
    pool = client.app.state.pool

    async def claim():
        return await queue.claim(pool, owner="w", lease_seconds=30, project_max_running=1)

    assert client.portal.call(claim).run_id == rid
    sql(client, "UPDATE jobs SET lease_until = now() - interval '1 second'")
    again = client.portal.call(claim)
    assert again is not None and again.run_id == rid and again.attempt == 2


def test_jobs_carry_their_project(client, caller):
    rid = start(client, setup(client)["id"])
    (job,) = sql(client, "SELECT project_id FROM jobs WHERE run_id = %s", rid)
    assert job["project_id"] == caller.principal.workspace


def test_the_worker_reports_liveness(client):
    settings = get_settings().model_copy(update={"worker_poll_seconds": 0.01})
    instance = worker.from_settings(client.app.state.pool, client.app.state.models, settings)
    assert not instance.alive(within=5)

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(instance.run(stop))
        await asyncio.sleep(0.1)
        alive = instance.alive(within=5)
        stop.set()
        await task
        return alive

    assert client.portal.call(scenario)
    assert not instance.alive(within=5)  # stopped
