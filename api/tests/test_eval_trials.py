from decimal import Decimal

import pytest

from app.config import get_settings
from app.runtime.evals import Comparison, Score, cache_key, gate
from tests.conftest import drain
from tests.test_durability import sql
from tests.test_release_api import BETTER_PROMPT, BROKEN_PROMPT, eval_of, new_version, setup
from tests.test_runs_api import run

PASS = Score(Decimal(1), {})
FAIL = Score(Decimal(0), {"checks": {"category_match": False}})


def test_tolerance_never_overrides_reliable_regressions_or_one_failed_safety_trial():
    ordinary = Comparison("ordinary", candidate=[PASS, PASS, FAIL], baseline=[PASS] * 3)
    assert gate([ordinary], Decimal("0.3333")).verdict == "fail"
    assert gate([ordinary], Decimal("0.3334")).verdict == "pass"
    ordinary.safety = True
    assert gate([ordinary], Decimal(1)).reasons[0] == "Safety case failed: ordinary, trial 3"
    regression = Comparison("stable", candidate=[FAIL] * 3, baseline=[PASS] * 3)
    assert gate([regression], Decimal(1)).verdict == "fail"
    forbidden = Score(Decimal(0), {"forbidden_tools": ["reset_password"]})
    ordinary.candidate[2] = forbidden
    verdict = gate([regression, ordinary], Decimal(1))
    assert verdict.reasons[0].startswith("Forbidden tool requested in ordinary, trial 3")
    assert verdict.reasons[1].startswith("Regressed: stable")
    with pytest.raises(ValueError):
        gate([Comparison("unfinished", candidate=[PASS], baseline=[])])


def test_cache_keys_bind_trial_version_rules_tool_output_input_and_budget():
    case = {
        "id": "c",
        "expected": {"category": "network"},
        "input": {"ticket": "vpn"},
        "recorded_tools": {"a": 1, "b": 2},
    }
    ref = "fake:triage"
    key = cache_key(case, "hash", 1, 100, ref)
    assert cache_key({**case, "recorded_tools": {"b": 2, "a": 1}}, "hash", 1, 100, ref) == key
    for field in case:
        assert cache_key({**case, field: None}, "hash", 1, 100, ref) != key
    assert cache_key(case, "other", 1, 100, ref) != key
    assert cache_key(case, "hash", 2, 100, ref) != key
    assert cache_key(case, "hash", 1, 101, ref) != key
    # Switching provider or model invalidates; the key and its scope aren't inputs at all.
    assert cache_key(case, "hash", 1, 100, "openai:fake-triage") != key


def trials(ev, side):
    return [t for row in ev["results"] for t in row[side + "_trials"]]


def test_cache_reuses_original_traces_and_can_be_bypassed(client):
    aid = setup(client)["id"]
    candidate = new_version(client, aid, BETTER_PROMPT)["id"]
    first = eval_of(client, aid, candidate)
    assert first["trials"] == 3
    for row in first["results"]:
        for side in ("candidate", "baseline"):
            assert [t["trial"] for t in row[side + "_trials"]] == [1, 2, 3]
    cached = eval_of(client, aid, candidate)
    assert cached["promotable"]
    assert sql(client, "SELECT id FROM runs WHERE eval_id=%s", cached["id"]) == []
    for side in ("candidate", "baseline"):
        assert all(t["cached"] for t in trials(cached, side))
        assert [t["run_id"] for t in trials(cached, side)] == [
            t["run_id"] for t in trials(first, side)
        ]
    changed = eval_of(client, aid, new_version(client, aid, BROKEN_PROMPT)["id"])
    assert all(t["cached"] for t in trials(changed, "baseline"))
    assert not any(t["cached"] for t in trials(changed, "candidate"))
    fresh = eval_of(client, aid, candidate, use_cache=False)
    assert not fresh["use_cache"]
    assert len(sql(client, "SELECT id FROM runs WHERE eval_id=%s", fresh["id"])) == 18


def test_frozen_cases_include_recordings_and_stale_suite_cannot_promote(client, monkeypatch):
    aid = setup(client)["id"]
    candidate = new_version(client, aid, BETTER_PROMPT)["id"]
    source = run(client, aid)
    saved = client.post(
        f"/agents/{aid}/cases",
        json={
            "run_id": source["id"],
            "expected_category": "network",
            "must_call": ["search_runbooks"],
        },
    ).json()
    eid = client.post(f"/agents/{aid}/evals", json={"candidate_version_id": candidate}).json()["id"]
    pending = client.get(f"/evals/{eid}").json()
    assert len(pending["results"]) == pending["case_count"] == 4
    assert pending["results"][0]["candidate_score"] is None
    sql(
        client,
        """UPDATE eval_cases SET expected='{"category":"hardware"}',
        recorded_tools='{}',input='{"ticket":"different"}' WHERE id=%s""",
        saved["id"],
    )
    monkeypatch.setattr(get_settings(), "gate_tolerance", Decimal("0.25"))
    assert drain(client) == 1
    ev = client.get(f"/evals/{eid}").json()
    assert ev["verdict"] == "pass" and ev["tolerance"] == 0
    assert ev["results"][-1]["expected"] == saved["expected"]
    assert not ev["promotable"]
    assert client.post(f"/agents/{aid}/promote", json={"eval_id": eid}).status_code == 409
    updated = eval_of(client, aid, candidate)
    assert updated["tolerance"] == 0.25
    # The edited case has no recordings: its runbook search ran live on both sides,
    # which the gate reports as a change, not a blocker.
    assert updated["verdict"] == "pass"
    assert any(r.startswith("Ran live (no matching recording)") for r in updated["reasons"])
    assert sum(t["cached"] for t in trials(updated, "candidate")) == 9
    sql(client, "DELETE FROM eval_cases WHERE id=%s", saved["id"])
    assert client.get(f"/evals/{eid}").json()["results"] == ev["results"]
