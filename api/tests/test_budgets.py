import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai import types

from app import queue
from app.config import get_settings
from app.runtime import budget
from app.runtime.gemini_model import GeminiModelClient
from app.runtime.model import BudgetExceeded, ModelRouter, Usage, UserMessage
from tests.test_durability import Crash, Model, crash_then_resume, sql, start
from tests.test_release_api import BETTER_PROMPT, eval_of, new_version
from tests.test_runs_api import VALID, load_sample, run, text_turn, tool_turn, use_model

PAID = "vertex:gemini-3.5-flash"


def test_cached_tokens_count_and_exhaustion_blocks_tools(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "run_token_budget", 20)
    turn = replace(tool_turn("search_runbooks", {"query": "vpn"}), usage=Usage(10, 5, 5))
    use_model(client, Model(turn))
    result = run(client, load_sample(client)["id"])
    assert result["error_code"] == "budget_exceeded"
    assert result["input_tokens"] == 15 and result["output_tokens"] == 5
    assert [s["kind"] for s in result["spans"]] == ["agent", "llm"]


def test_exact_budget_allows_final_answer(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "run_token_budget", 15)
    use_model(client, Model(text_turn(VALID)))
    assert run(client, load_sample(client)["id"])["status"] == "succeeded"


def test_resume_keeps_usage_and_original_allowance(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "run_token_budget", 29)
    use_model(client, Model(text_turn("bad json"), Crash(), text_turn(VALID)))
    rid = start(client, load_sample(client)["id"])
    monkeypatch.setattr(get_settings(), "run_token_budget", 1000)
    crash_then_resume(client)
    result = client.get(f"/runs/{rid}").json()
    assert result["error_code"] == "budget_exceeded"
    assert result["input_tokens"] + result["output_tokens"] == 30


@pytest.mark.parametrize("kind,limit", [("runs", 5), ("evals", 3)])
def test_concurrent_session_limits(client, caller, kind, limit):
    caller.act_as(project=caller.principal.workspace, role="demo")
    aid = load_sample(client)["id"]
    body = (
        {"ticket": "VPN"}
        if kind == "runs"
        else {"candidate_version_id": new_version(client, aid, BETTER_PROMPT)["id"]}
    )

    def submit(_):
        return client.post(f"/agents/{aid}/{kind}", json=body).status_code

    with ThreadPoolExecutor(max_workers=8) as executor:
        codes = list(executor.map(submit, range(8)))
    assert codes.count(202) == limit and codes.count(429) == 8 - limit


@pytest.fixture
def demo(client, caller, monkeypatch):
    caller.act_as(project=caller.principal.workspace, role="demo")
    monkeypatch.setattr(get_settings(), "sample_agent_model", PAID)
    sql(client, "DELETE FROM demo_spend")
    return load_sample(client)["id"]


def test_global_reservation_serializes_workers(client, demo, monkeypatch, no_preflight):
    monkeypatch.setattr(get_settings(), "demo_daily_budget_usd", Decimal("0.30"))
    for _ in range(2):
        start(client, demo)

    async def compete(pool):
        lease = await queue.claim(pool, owner="test", lease_seconds=30)
        assert lease and lease.is_demo
        try:
            return await budget.reserve(pool, lease, PAID, lease.token_budget)
        except BudgetExceeded:
            return None

    async def both(pool):
        return await asyncio.gather(compete(pool), compete(pool))

    results = client.portal.call(both, client.app.state.pool)
    assert results.count(None) == 1


def test_demo_charges_actual_usage_and_rejects_over_budget_eval(client, demo, monkeypatch):
    model = Model(replace(text_turn(VALID), model=PAID))
    client.app.state.models = ModelRouter({"vertex": model, "fake": model})
    assert run(client, demo)["status"] == "succeeded"
    assert sql(client, "SELECT committed_usd FROM demo_spend") == [
        {"committed_usd": Decimal("0.000060")}
    ]
    monkeypatch.setattr(get_settings(), "demo_daily_budget_usd", Decimal(0))
    candidate = new_version(client, demo, BETTER_PROMPT)
    result = eval_of(client, demo, candidate["id"])
    assert result["status"] == "error" and result["verdict"] is None
    assert run(client, demo)["error_code"] == "spend_cap"
    assert model.calls == 2  # first offline candidate ran, paid baseline was blocked


def test_crashed_paid_call_keeps_its_reservation(client, demo, monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_daily_budget_usd", Decimal("0.30"))
    model = Model(Crash(), replace(text_turn(VALID), model=PAID))
    client.app.state.models = ModelRouter({"vertex": model})
    rid = start(client, demo)
    crash_then_resume(client)
    assert client.get(f"/runs/{rid}").json()["error_code"] == "usage_unknown"
    assert model.calls == 1


def test_gemini_bounds_generation_by_remaining_prompt_allowance(monkeypatch):
    sdk = MagicMock()
    monkeypatch.setattr("app.runtime.gemini_model.genai.Client", lambda **kw: sdk)
    models = sdk.aio.models
    models.count_tokens = AsyncMock(return_value=types.CountTokensResponse(total_tokens=20))

    async def stream():
        for text in (VALID[:10], VALID[10:]):
            yield types.GenerateContentResponse(
                candidates=[types.Candidate(content=types.Content(parts=[types.Part(text=text)]))]
            )
        yield types.GenerateContentResponse(
            usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=20)
        )

    models.generate_content_stream = AsyncMock(return_value=stream())
    client = GeminiModelClient(project="test")

    def generate(limit):
        return asyncio.run(
            client.generate(
                model=PAID,
                system="test",
                messages=[UserMessage("x")],
                tools=[],
                remaining_tokens=limit,
            )
        )

    with pytest.raises(BudgetExceeded):
        generate(20)
    models.generate_content_stream.assert_not_called()
    turn = generate(35)
    assert turn.text == VALID and turn.ttft_ms is not None
    assert models.generate_content_stream.call_args.kwargs["config"].max_output_tokens == 15


@pytest.mark.parametrize("role", ["user", "demo"])
def test_all_paid_callers_share_budget(client, caller, monkeypatch, role):
    caller.act_as(project=caller.principal.workspace, role=role)
    monkeypatch.setattr(get_settings(), "sample_agent_model", PAID)
    monkeypatch.setattr(get_settings(), "demo_daily_budget_usd", Decimal(0))
    model = Model(replace(text_turn(VALID), model=PAID))
    client.app.state.models = ModelRouter({"vertex": model})
    result = run(client, load_sample(client)["id"])
    assert result["error_code"] == "spend_cap"
    assert model.calls == 0


def test_signed_in_unpriced_model_is_blocked_before_dispatch(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "sample_agent_model", "vertex:gemini-unpriced")
    model = Model(text_turn(VALID))
    client.app.state.models = ModelRouter({"vertex": model})
    assert run(client, load_sample(client)["id"])["error_code"] == "spend_cap"
    assert model.calls == 0


def test_paid_unknown_usage_consumes_allowance_even_with_spare_money(client, demo, monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_daily_budget_usd", Decimal("10"))
    model = Model(Crash(), replace(text_turn(VALID), model=PAID))
    client.app.state.models = ModelRouter({"vertex": model})
    rid = start(client, demo)
    crash_then_resume(client)
    result = client.get(f"/runs/{rid}").json()
    assert result["error_code"] == "usage_unknown"
    assert model.calls == 1
    (uncertain,) = [s for s in result["spans"] if s["kind"] == "llm"]
    assert uncertain["attrs"]["reserved_tokens"] == get_settings().run_token_budget
    assert uncertain["input_tokens"] is None and uncertain["output_tokens"] is None
    assert result["input_tokens"] == result["output_tokens"] == 0
    assert result["cost_usd"] is None
    (metric,) = client.get("/metrics").json()["versions"]
    assert metric["cost_usd"] is None
    assert sql(client, "SELECT committed_usd FROM demo_spend")[0]["committed_usd"] > 0


def test_uncertain_paid_turn_preserves_prior_confirmed_usage(client, demo, monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_daily_budget_usd", Decimal("10"))
    model = Model(replace(text_turn("bad json"), model=PAID), Crash())
    client.app.state.models = ModelRouter({"vertex": model})
    rid = start(client, demo)
    crash_then_resume(client)
    result = client.get(f"/runs/{rid}").json()
    assert result["error_code"] == "usage_unknown" and model.calls == 2
    assert result["input_tokens"] == 10 and result["output_tokens"] == 5
    assert result["cost_usd"] is None
    spans = [s for s in result["spans"] if s["kind"] == "llm"]
    assert spans[1]["attrs"]["reserved_tokens"] == get_settings().run_token_budget - 15
