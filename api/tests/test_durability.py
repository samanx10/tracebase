"""Crash a job at an exact point, let the next worker resume it, check nothing ran twice.

`Crash` is a BaseException, so it gets past every `except Exception` and stops the job
the way a killed process would: nothing after it runs, the job keeps its lease, and
spans and tool calls stay half-written. Expiring the lease then plays the part of time
passing, and the next `drain` is the worker that picks the job up.
"""

import asyncio
from collections.abc import Sequence
from typing import Any

import pytest
from pydantic import BaseModel

from app import queue, worker
from app.config import get_settings
from app.queue import LeaseLost
from app.runtime import agent
from app.runtime.fake_model import FakeModelClient
from app.runtime.model import Message, ModelRouter, ModelTurn, ToolCall, ToolSpec, Usage
from app.runtime.spans import SpanWriter
from app.tools import REGISTRY, Tool, _spec
from tests.conftest import drain
from tests.test_release_api import BETTER_PROMPT, new_version, setup
from tests.test_runs_api import VALID, load_sample, text_turn


class Crash(BaseException):
    """The worker process dying."""


class Model:
    """Plays back turns; a BaseException in the list is raised instead of returned."""

    def __init__(self, *turns: ModelTurn | BaseException):
        self.turns = list(turns)
        self.calls = 0

    async def generate(
        self,
        *,
        model: str,
        system: str,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        remaining_tokens: int,
    ) -> ModelTurn:
        turn = self.turns[min(self.calls, len(self.turns) - 1)]
        self.calls += 1
        if isinstance(turn, BaseException):
            raise turn
        return turn


def calls_turn(*names: str) -> ModelTurn:
    calls = tuple(ToolCall(f"c{i}", name, {"q": "vpn"}) for i, name in enumerate(names))
    return ModelTurn(text=None, tool_calls=calls, usage=Usage(10, 5), model="fake-triage")


class Args(BaseModel):
    q: str


def add_tool(monkeypatch, name: str, fn, risk: str = "low") -> None:
    tool = Tool(spec=_spec(name, name, Args), args_model=Args, fn=fn, risk=risk)  # type: ignore[arg-type]
    monkeypatch.setitem(REGISTRY, name, tool)


def make_agent(client, tools: list[str]) -> str:
    body = {"name": "D", "slug": "d", "system_prompt": "p", "model": "fake-triage", "tools": tools}
    res = client.post("/agents", json=body)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def start(client, agent_id: str) -> str:
    res = client.post(f"/agents/{agent_id}/runs", json={"ticket": "VPN is down"})
    assert res.status_code == 202, res.text
    return res.json()["id"]


def use(client, model) -> None:
    client.app.state.models = ModelRouter({"fake": model})


async def _sql(pool, query: str, params: Sequence[Any]) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        cur = await conn.execute(query, params)
        return await cur.fetchall() if cur.description else []


def sql(client, query: str, *params: Any) -> list[dict[str, Any]]:
    return client.portal.call(_sql, client.app.state.pool, query, params)


def expire_leases(client) -> None:
    sql(
        client, "UPDATE jobs SET lease_until = now() - interval '1 second' WHERE status = 'running'"
    )


async def _drain_until_crash(pool, models) -> bool:
    try:
        await worker.drain(pool, models)
    except Crash:
        return True
    return False


def crashes(client) -> bool:
    """Drains until the worker 'dies'. Caught here, at the top of the coroutine: a
    BaseException that reaches the test client's event loop would tear the loop down."""
    return client.portal.call(_drain_until_crash, client.app.state.pool, client.app.state.models)


def crash_then_resume(client) -> None:
    assert crashes(client)
    expire_leases(client)
    assert drain(client) == 1


# ---------------------------------------------------------------- resume


@pytest.mark.parametrize(("risk", "flaky_calls"), [("low", 2), ("high", 1)])
def test_a_crashed_run_resumes_and_finished_tools_are_not_rerun(
    client, monkeypatch, risk, flaky_calls
):
    """Two tools in one turn; the worker dies inside the second one."""
    counts = {"steady": 0, "flaky": 0}

    def steady(args: Args) -> dict:
        counts["steady"] += 1
        return {"results": ["rb_vpn"]}

    def flaky(args: Args) -> dict:
        counts["flaky"] += 1
        if counts["flaky"] == 1:
            raise Crash
        return {"done": True}

    add_tool(monkeypatch, "steady", steady)
    add_tool(monkeypatch, "flaky", flaky, risk)
    model = Model(calls_turn("steady", "flaky"), text_turn(VALID))
    use(client, model)
    run_id = start(client, make_agent(client, ["flaky", "steady"]))

    if risk == "high":
        assert drain(client) == 1
        pending = client.get(f"/runs/{run_id}").json()["approvals"][0]
        assert client.post(
            f"/runs/{run_id}/approvals/{pending['id']}", json={"decision": "approved"}
        ).is_success
    assert crashes(client)
    executions = sql(
        client,
        "SELECT tool, status FROM tool_executions WHERE run_id = %s ORDER BY call_index",
        run_id,
    )
    assert executions == [
        {"tool": "steady", "status": "done"},
        {"tool": "flaky", "status": "started"},
    ]

    expire_leases(client)
    assert drain(client) == 1

    result = client.get(f"/runs/{run_id}").json()
    assert result["status"] == "succeeded", result
    assert counts == {"steady": 1, "flaky": flaky_calls}
    assert model.calls == 2  # the first turn was checkpointed, not asked for again

    spans = result["spans"]
    assert [s["seq"] for s in spans] == list(range(len(spans)))
    assert [s["kind"] for s in spans].count("agent") == 1
    root = spans[0]
    assert root["status"] == "ok" and root["attrs"]["attempt"] == 2
    assert all(s["parent_id"] == root["id"] for s in spans[1:])
    lost = [s for s in spans if s["attrs"].get("error") == "worker_lost"]
    assert [s["name"] for s in lost] == ["tool.flaky"]
    replayed = [s for s in spans if s["attrs"].get("replayed")]
    assert [s["name"] for s in replayed] == ([] if risk == "high" else ["tool.steady"])
    resumed_flaky = [s for s in spans if s["attrs"].get("outcome_unknown")]
    assert len(resumed_flaky) == 1
    if risk == "high":
        assert resumed_flaky[0]["output"]["error"] == "outcome_unknown"
    assert sql(client, "SELECT status FROM jobs WHERE run_id = %s", run_id) == [{"status": "done"}]


def test_a_crash_before_the_first_answer_restarts_the_step(client):
    use(client, Model(Crash(), text_turn(VALID)))
    run_id = start(client, make_agent(client, []))
    crash_then_resume(client)

    result = client.get(f"/runs/{run_id}").json()
    assert result["status"] == "succeeded"
    spans = result["spans"]
    assert [(s["kind"], s["status"]) for s in spans] == [
        ("agent", "ok"),
        ("llm", "error"),
        ("llm", "ok"),
    ]
    assert spans[1]["attrs"]["error"] == "worker_lost"
    # Only the call that answered counts toward the run's tokens.
    assert result["input_tokens"] == spans[2]["input_tokens"]


def test_a_crash_after_the_run_finished_does_not_run_it_again(client, monkeypatch):
    use(client, FakeModelClient())
    run_id = start(client, load_sample(client)["id"])
    real_complete = queue.complete

    async def complete_then_die(pool, lease):
        monkeypatch.setattr(queue, "complete", real_complete)
        raise Crash

    monkeypatch.setattr(queue, "complete", complete_then_die)
    assert crashes(client)
    first = client.get(f"/runs/{run_id}").json()
    assert first["status"] == "succeeded"

    expire_leases(client)
    assert drain(client) == 1
    again = client.get(f"/runs/{run_id}").json()
    assert again["finished_at"] == first["finished_at"]
    assert len(again["spans"]) == len(first["spans"])
    assert sql(client, "SELECT status FROM jobs WHERE run_id = %s", run_id) == [{"status": "done"}]


def test_a_job_that_keeps_crashing_is_given_up(client):
    use(client, Model(Crash()))
    run_id = start(client, make_agent(client, []))
    for _ in range(3):
        assert crashes(client)
        expire_leases(client)
    assert drain(client) == 1  # the fourth claim gives up instead of trying again

    result = client.get(f"/runs/{run_id}").json()
    assert result["status"] == "failed" and result["error_code"] == "retries_exhausted"
    assert all(s["status"] != "running" for s in result["spans"])
    job = sql(client, "SELECT status, attempts FROM jobs WHERE run_id = %s", run_id)
    assert job == [{"status": "failed", "attempts": 4}]


def test_an_interrupted_eval_resumes_without_rerunning_scored_cases(client):
    """Every case run takes two model calls; the worker dies on the fifth call overall."""
    setup(client)
    agent = load_sample(client)
    v2 = new_version(client, agent["id"], BETTER_PROMPT)
    fake = FakeModelClient()

    class DiesOnce:
        calls = 0

        async def generate(self, **kw):
            self.calls += 1
            if self.calls == 5:
                raise Crash
            return await fake.generate(**kw)

    model = DiesOnce()
    use(client, model)
    res = client.post(f"/agents/{agent['id']}/evals", json={"candidate_version_id": v2["id"]})
    crash_then_resume(client)

    ev = client.get(f"/evals/{res.json()['id']}").json()
    assert ev["status"] == "done" and ev["verdict"] == "pass"
    # 3 cases x 3 trials x 2 versions x 2 calls, plus the one that died: nothing finished ran twice.
    assert model.calls == 37
    runs = sql(client, "SELECT status FROM runs WHERE eval_id = %s", ev["id"])
    assert len(runs) == 18 and all(r["status"] == "succeeded" for r in runs)


# ---------------------------------------------------------------- the queue itself


def test_a_worker_that_lost_its_lease_cannot_write(client):
    use(client, FakeModelClient())
    run_id = start(client, load_sample(client)["id"])
    pool = client.app.state.pool
    stale = client.portal.call(lambda: queue.claim(pool, owner="a", lease_seconds=30))
    writer = client.portal.call(SpanWriter.resume, pool, run_id, stale, None)
    expire_leases(client)
    fresh = client.portal.call(lambda: queue.claim(pool, owner="b", lease_seconds=30))
    assert stale.job_id == fresh.job_id and stale.token != fresh.token

    with pytest.raises(LeaseLost):
        client.portal.call(queue.heartbeat, pool, stale)
    with pytest.raises(LeaseLost):
        client.portal.call(agent.execute_run, pool, client.app.state.models, run_id, stale)
    assert client.get(f"/runs/{run_id}").json()["status"] == "queued"

    client.portal.call(worker.process, pool, client.app.state.models, fresh)
    result = client.get(f"/runs/{run_id}").json()
    assert result["status"] == "succeeded"
    with pytest.raises(LeaseLost):
        client.portal.call(writer.finish, result["spans"][0]["id"])
    with pytest.raises(LeaseLost):
        client.portal.call(lambda: writer.start(kind="tool", name="stale"))
    with pytest.raises(LeaseLost):
        client.portal.call(writer.abandon_open)
    assert client.get(f"/runs/{run_id}").json()["spans"] == result["spans"]


def test_concurrent_claims_never_share_a_job(client, monkeypatch):
    # One project here, so lift the per-project cap the fair claim applies.
    monkeypatch.setattr(get_settings(), "project_max_running", 10)
    agent_id = load_sample(client)["id"]
    for _ in range(4):
        start(client, agent_id)
    pool = client.app.state.pool

    async def claim_many():
        return await asyncio.gather(
            *(queue.claim(pool, owner=f"w{i}", lease_seconds=30) for i in range(10))
        )

    leases = [lease for lease in client.portal.call(claim_many) if lease is not None]
    assert len(leases) == 4
    assert len({lease.job_id for lease in leases}) == 4


def test_an_infrastructure_error_retries_the_job_later(client, monkeypatch):
    async def broken(*args, **kwargs):
        raise OSError("connection reset")

    monkeypatch.setattr(worker.agent, "execute_run", broken)
    run_id = start(client, load_sample(client)["id"])
    assert drain(client) == 1  # handed back with a backoff, so not due again yet
    job = sql(
        client,
        "SELECT status, attempts, last_error, run_after > now() AS later FROM jobs"
        " WHERE run_id = %s",
        run_id,
    )
    assert job == [
        {
            "status": "queued",
            "attempts": 1,
            "last_error": "OSError: connection reset",
            "later": True,
        }
    ]


def test_shutdown_hands_in_flight_jobs_back(client):
    """SIGTERM mid-run: the job goes back to the queue at once, without using an attempt."""
    run_id = start(client, load_sample(client)["id"])
    pool = client.app.state.pool

    async def scenario() -> None:
        entered = asyncio.Event()

        class Hangs:
            async def generate(self, **kw):
                entered.set()
                await asyncio.Event().wait()

        w = worker.Worker(
            pool,
            ModelRouter({"fake": Hangs()}),  # type: ignore[dict-item]
            concurrency=1,
            poll_seconds=0.01,
            lease_seconds=30,
            shutdown_grace_seconds=0.05,
        )
        stop = asyncio.Event()
        task = asyncio.create_task(w.run(stop))
        await entered.wait()
        stop.set()
        await task

    client.portal.call(scenario)
    job = sql(client, "SELECT status, attempts, lease_token FROM jobs WHERE run_id = %s", run_id)
    assert job == [{"status": "queued", "attempts": 0, "lease_token": None}]

    use(client, FakeModelClient())
    assert drain(client) == 1
    result = client.get(f"/runs/{run_id}").json()
    assert result["status"] == "succeeded" and result["spans"][0]["attrs"]["attempt"] == 1


def test_gather_preserves_nested_parents_and_restores_context_after_errors(client):
    pool = client.app.state.pool
    rid = start(client, load_sample(client)["id"])

    async def scenario():
        lease = await queue.claim(pool, owner="trace", lease_seconds=30)
        assert lease
        writer = await SpanWriter.resume(pool, rid, lease, None)
        barrier = asyncio.Barrier(2)

        async def branch(name: str):
            async with writer.span(kind="tool", name=name):
                await barrier.wait()
                async with writer.span(kind="llm", name=f"{name}.child") as child:
                    child.output = {"branch": name}

        async with writer.span(kind="agent", name="root"):
            await asyncio.gather(branch("left"), branch("right"))
            with pytest.raises(ValueError):
                async with writer.span(kind="tool", name="failed"):
                    raise ValueError("private diagnostic")
            async with writer.span(kind="tool", name="after"):
                pass

    client.portal.call(scenario)
    spans = client.get(f"/runs/{rid}").json()["spans"]
    assert [s["seq"] for s in spans] == list(range(7))
    by_name = {s["name"]: s for s in spans}
    for name in ("left", "right", "failed", "after"):
        assert by_name[name]["parent_id"] == by_name["root"]["id"]
    for name in ("left", "right"):
        child = by_name[f"{name}.child"]
        assert child["parent_id"] == by_name[name]["id"]
        assert child["output"] == {"branch": name}
    assert by_name["failed"]["status"] == "error"
    assert by_name["failed"]["attrs"] == {"error": "ValueError"}


@pytest.mark.parametrize("kind", ["run", "eval"])
def test_checkpoint_database_blip_retries_and_resumes(client, monkeypatch, kind):
    from psycopg import OperationalError

    from app.runtime import checkpoint

    aid = setup(client)["id"]
    original = checkpoint.save
    calls = 0

    async def flaky(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OperationalError("temporary disconnect after tool result")
        return await original(*args, **kwargs)

    monkeypatch.setattr(checkpoint, "save", flaky)
    if kind == "run":
        key = start(client, aid)
        predicate = "run_id"
    else:
        candidate = new_version(client, aid, BETTER_PROMPT)
        key = client.post(
            f"/agents/{aid}/evals", json={"candidate_version_id": candidate["id"]}
        ).json()["id"]
        predicate = "eval_id"
    assert drain(client) == 1
    (job,) = sql(
        client,
        f"SELECT status, attempts, run_after > now() AS later FROM jobs WHERE {predicate}=%s",
        key,
    )
    assert job == {"status": "queued", "attempts": 1, "later": True}
    sql(client, "UPDATE jobs SET run_after=now() WHERE status='queued'")
    assert drain(client) == 1
    path = f"/runs/{key}" if kind == "run" else f"/evals/{key}"
    assert client.get(path).json()["status"] == ("succeeded" if kind == "run" else "done")
    rows = sql(
        client,
        "SELECT attempts FROM tool_executions WHERE run_id IN"
        " (SELECT id FROM runs WHERE id=%s OR eval_id=%s)",
        key,
        key,
    )
    assert rows and all(row["attempts"] == 1 for row in rows)


@pytest.mark.parametrize("kind", ["run", "eval"])
def test_exhaustion_closes_runs_and_preserves_recorded_usage(client, kind):
    aid = setup(client)["id"]
    use(client, Model(text_turn("invalid json"), Crash()))
    if kind == "run":
        key = start(client, aid)
    else:
        candidate = new_version(client, aid, BETTER_PROMPT)
        key = client.post(
            f"/agents/{aid}/evals", json={"candidate_version_id": candidate["id"]}
        ).json()["id"]
    for _ in range(3):
        assert crashes(client)
        expire_leases(client)
    assert drain(client) == 1
    runs = sql(
        client,
        "SELECT id,status,input_tokens,output_tokens,cost_usd FROM runs WHERE id=%s OR eval_id=%s",
        key,
        key,
    )
    assert runs
    for row in runs:
        assert row["status"] == "failed"
        (totals,) = sql(
            client,
            "SELECT sum(input_tokens) AS input_tokens, sum(output_tokens) AS output_tokens"
            " FROM spans WHERE run_id=%s AND kind='llm' AND status='ok'",
            row["id"],
        )
        assert row["input_tokens"] == totals["input_tokens"] > 0
        assert row["output_tokens"] == totals["output_tokens"] > 0
        assert row["cost_usd"] == 0
        assert not sql(
            client, "SELECT id FROM spans WHERE run_id=%s AND status='running'", row["id"]
        )
    if kind == "eval":
        assert client.get(f"/evals/{key}").json()["status"] == "error"
