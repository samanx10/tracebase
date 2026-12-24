"""The gate's cost rule: the mean cost per run may not rise past the allowed increase."""

from decimal import Decimal

import pytest

from app.config import get_settings
from app.runtime import pricing
from app.runtime.evals import Comparison, Score, SideCost, cost_rule, gate
from tests.test_durability import sql
from tests.test_release_api import BETTER_PROMPT, eval_of, new_version, setup

PASS = Score(Decimal(1), {})
LIMIT = Decimal("0.15")


def cost(value: str | None, unpriced: int = 0) -> SideCost:
    return SideCost(None if value is None else Decimal(value), unpriced)


def test_only_an_increase_past_the_limit_blocks():
    assert cost_rule(cost("0.0023"), cost("0.002"), LIMIT) == (
        None,
        "Cost per run +15.0% ($0.002 to $0.0023), limit +15%",
    )
    assert cost_rule(cost("0.00214"), cost("0.00155"), LIMIT) == (
        "Cost per run up 38.1% ($0.00155 to $0.00214), limit +15%",
        None,
    )
    # Just past the limit isn't shown as if it were on it.
    blocked, _ = cost_rule(cost("0.0023001"), cost("0.002"), LIMIT)
    assert blocked and "up 15.0050%" in blocked
    cheaper = cost_rule(cost("0.001"), cost("0.002"), Decimal(0))
    assert cheaper == (None, "Cost per run -50.0% ($0.002 to $0.001), limit +0%")
    unlimited = cost_rule(cost("0.02"), cost("0.002"), None)
    assert unlimited == (None, "Cost per run +900.0% ($0.002 to $0.02), no limit")


def test_costs_that_cannot_be_compared_are_noted_not_judged():
    assert cost_rule(cost(None, 3), cost("0.002"), LIMIT) == (
        None,
        "Cost not compared: 3 trials with no known price",
    )
    # From the free offline model to a paid one: no percentage to hold against a limit.
    assert cost_rule(cost("0.002"), cost("0"), LIMIT) == (
        None,
        "Cost not compared: live is free, cost per run went from $0.00 to $0.002",
    )
    assert cost_rule(cost("0"), cost("0"), LIMIT) == (None, None)


def test_cost_alone_fails_the_gate_and_comes_after_quality_reasons():
    same = [Comparison("vpn", candidate=[PASS] * 3, baseline=[PASS] * 3)]
    dear = (cost("0.003"), cost("0.002"))
    verdict = gate(same, costs=dear, max_cost_increase=LIMIT)
    assert verdict.verdict == "fail" and verdict.reasons[0].startswith("Cost per run up 50.0%")
    assert gate(same, costs=dear, max_cost_increase=None).verdict == "pass"
    worse = [Comparison("vpn", candidate=[Score(Decimal(0), {})] * 3, baseline=[PASS] * 3)]
    reasons = gate(worse, costs=dear, max_cost_increase=LIMIT).reasons
    assert [r.split()[0] for r in reasons[:3]] == ["Regressed:", "Mean", "Cost"]


@pytest.fixture
def priced(monkeypatch):
    """The offline model with a price, so a longer prompt really costs more."""
    rate = Decimal(10)
    table = {"fake:triage": {"input": rate, "cached_input": rate, "output": rate}}
    monkeypatch.setattr(pricing, "load_prices", lambda: table)


LONG_PROMPT = BETTER_PROMPT + "\nBackground: the office is open on weekdays." * 60


def test_a_dearer_version_is_blocked_end_to_end(client, priced):
    aid = setup(client)["id"]
    dear = new_version(client, aid, LONG_PROMPT)["id"]
    ev = eval_of(client, aid, dear)
    assert ev["candidate_score"] == ev["baseline_score"] == 1.0
    assert ev["verdict"] == "fail" and ev["promotable"] is False
    assert ev["reasons"][0].startswith("Cost per run up ") and "limit +15%" in ev["reasons"][0]
    assert ev["max_cost_increase"] == 0.15
    assert ev["candidate_cost_usd"] > ev["baseline_cost_usd"] * 1.15
    res = client.post(f"/agents/{aid}/promote", json={"eval_id": ev["id"]})
    assert res.status_code == 409
    # Cached trials spend nothing now but still count what the version costs.
    again = eval_of(client, aid, dear)
    assert again["spend"]["runs"] == 0 and again["verdict"] == "fail"
    assert again["candidate_cost_usd"] == ev["candidate_cost_usd"]
    # A small change stays inside the limit.
    assert eval_of(client, aid, new_version(client, aid, BETTER_PROMPT)["id"])["verdict"] == "pass"


def test_the_agents_policy_sets_the_limit_and_changing_it_stales_a_pass(client, priced):
    aid = setup(client)["id"]
    dear = new_version(client, aid, LONG_PROMPT)["id"]
    path = f"/agents/{aid}"
    no_limit = {"release_policy": {"trials": 1, "max_cost_increase": None}}
    assert client.patch(path, json=no_limit).json()["release_policy"]["max_cost_increase"] is None
    ev = eval_of(client, aid, dear)
    assert ev["max_cost_increase"] is None and ev["promotable"] is True
    client.patch(path, json={"release_policy": {"trials": 1, "max_cost_increase": 0.123456}})
    assert client.get(f"/evals/{ev['id']}").json()["promotable"] is False
    assert client.post(f"{path}/promote", json={"eval_id": ev["id"]}).status_code == 409
    ev = eval_of(client, aid, dear)
    assert ev["max_cost_increase"] == 0.1235 and ev["policy_matches"] is True
    assert ev["verdict"] == "fail"
    for bad in (-0.1, 11):
        res = client.patch(path, json={"release_policy": {"max_cost_increase": bad}})
        assert res.status_code == 422


def test_the_limit_is_frozen_into_a_queued_eval(client, priced, monkeypatch):
    aid = setup(client)["id"]
    ev = eval_of(client, aid, new_version(client, aid, BETTER_PROMPT)["id"])
    monkeypatch.setattr(get_settings(), "gate_max_cost_increase", Decimal(0))
    # Without a limit in the agent's policy, a new server default doesn't stale old passes.
    assert client.get(f"/evals/{ev['id']}").json()["promotable"] is True
    with pytest.raises(Exception, match="immutable"):
        sql(client, "UPDATE eval_runs SET max_cost_increase = 1 WHERE id = %s", ev["id"])


def test_unpriced_models_pass_with_a_note(client, monkeypatch):
    monkeypatch.setattr(pricing, "load_prices", lambda: {})
    aid = setup(client)["id"]
    ev = eval_of(client, aid, new_version(client, aid, LONG_PROMPT)["id"])
    assert ev["verdict"] == "pass" and ev["candidate_cost_usd"] is None
    assert "Cost not compared: 18 trials with no known price" in ev["reasons"]
