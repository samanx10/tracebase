"""The release loop end to end: version, case, eval, gate, promote, roll back, metrics.

The fake model reads the prompt's category list (see fake_model.py), so removing
"security" from the sample prompt is a real regression the gate must catch.
"""

from decimal import Decimal

from app.runtime.evals import Comparison, Score, gate, score_case
from app.runtime.fake_model import FakeModelClient
from app.sample_agent import SAMPLE_CASES, SYSTEM_PROMPT
from tests.conftest import drain
from tests.test_runs_api import load_sample, run, use_model

BROKEN_PROMPT = SYSTEM_PROMPT.replace("security|", "")
BETTER_PROMPT = SYSTEM_PROMPT + "\nBe brief in the summary."


def version_body(prompt: str) -> dict:
    return {
        "system_prompt": prompt,
        "model": "fake-triage",
        "tools": ["search_runbooks"],
        "max_steps": 6,
    }


def new_version(client, agent_id: str, prompt: str) -> dict:
    res = client.post(f"/agents/{agent_id}/versions", json=version_body(prompt))
    assert res.status_code == 201, res.text
    return res.json()


def eval_of(client, agent_id: str, version_id: str, *, use_cache: bool = True) -> dict:
    res = client.post(
        f"/agents/{agent_id}/evals",
        json={"candidate_version_id": version_id, "use_cache": use_cache},
    )
    assert res.status_code == 202, res.text
    drain(client)
    detail = client.get(f"/evals/{res.json()['id']}")
    assert detail.status_code == 200, detail.text
    return detail.json()


def setup(client) -> dict:
    use_model(client, FakeModelClient())
    return load_sample(client)


# ---------------------------------------------------------------- versions and cases


def test_sample_agent_comes_with_its_cases(client):
    agent = setup(client)
    assert agent["case_count"] == len(SAMPLE_CASES)
    cases = client.get(f"/agents/{agent['id']}/cases").json()["cases"]
    assert [c["expected"]["category"] for c in cases] == ["network", "access", "security"]
    # Loading again doesn't duplicate them.
    assert load_sample(client)["case_count"] == len(SAMPLE_CASES)


def test_a_new_version_is_numbered_and_not_live(client):
    agent = setup(client)
    v2 = new_version(client, agent["id"], BETTER_PROMPT)
    assert v2["number"] == 2
    detail = client.get(f"/agents/{agent['id']}").json()
    assert detail["live_version"] == 1
    assert [(v["number"], v["is_live"]) for v in detail["versions"]] == [(2, False), (1, True)]


def test_an_identical_version_is_refused(client):
    agent = setup(client)
    res = client.post(f"/agents/{agent['id']}/versions", json=version_body(SYSTEM_PROMPT))
    assert res.status_code == 409 and "v1" in res.json()["detail"]


def test_save_a_run_as_a_case_once(client):
    agent = setup(client)
    r = run(client, agent["id"], "The printer on floor 3 shows offline.")
    body = {"run_id": r["id"], "expected_category": "hardware"}
    res = client.post(f"/agents/{agent['id']}/cases", json=body)
    assert res.status_code == 201, res.text
    case = res.json()
    assert case["expected"] == {"category": "hardware"}
    assert case["input"]["ticket"] == "The printer on floor 3 shows offline."
    assert case["source_run_id"] == r["id"]
    assert client.get(f"/runs/{r['id']}").json()["saved_case_id"] == case["id"]
    assert client.post(f"/agents/{agent['id']}/cases", json=body).status_code == 409


def test_cases_and_versions_are_project_scoped(client, caller):
    agent = setup(client)
    r = run(client, agent["id"])
    caller.act_as(project="prj_someone_else")
    aid = agent["id"]
    assert client.get(f"/agents/{aid}/cases").status_code == 404
    assert client.post(f"/agents/{aid}/versions", json=version_body("x")).status_code == 404
    body = {"run_id": r["id"], "expected_category": "network"}
    assert client.post(f"/agents/{aid}/cases", json=body).status_code == 404


# ---------------------------------------------------------------- eval and gate


def test_a_harmless_change_passes_the_gate(client):
    agent = setup(client)
    v2 = new_version(client, agent["id"], BETTER_PROMPT)
    ev = eval_of(client, agent["id"], v2["id"])
    assert ev["status"] == "done" and ev["verdict"] == "pass"
    assert ev["candidate_score"] == 1.0 and ev["baseline_score"] == 1.0
    assert ev["case_count"] == 3 and len(ev["results"]) == 3
    assert ev["promotable"] is True
    assert ev["candidate_version"] == 2 and ev["baseline_version"] == 1


def test_the_gate_catches_a_planted_regression(client):
    agent = setup(client)
    v2 = new_version(client, agent["id"], BROKEN_PROMPT)
    ev = eval_of(client, agent["id"], v2["id"])
    assert ev["verdict"] == "fail" and ev["promotable"] is False
    assert ev["candidate_score"] < ev["baseline_score"]
    assert ev["reasons"][0].startswith("Regressed: Phishing email reported")
    assert "category_match" in ev["reasons"][0]
    phishing = next(r for r in ev["results"] if r["name"] == "Phishing email reported")
    assert phishing["candidate_detail"]["got"] == "other"
    assert phishing["candidate_detail"]["checks"] == {
        "category_match": False,
        "schema_valid": True,
        "must_call": True,
    }
    assert phishing["baseline_score"] == 1.0


def test_eval_runs_stay_out_of_traffic(client):
    agent = setup(client)
    v2 = new_version(client, agent["id"], BETTER_PROMPT)
    ev = eval_of(client, agent["id"], v2["id"])
    assert client.get("/runs").json()["runs"] == []
    assert client.get(f"/agents/{agent['id']}").json()["run_count"] == 0
    # ...but each one is a full run with a trace, linked from the eval.
    eval_run = client.get(f"/runs/{ev['results'][0]['candidate_run_id']}").json()
    assert eval_run["eval_id"] == ev["id"] and eval_run["spans"]


def test_eval_preconditions(client):
    agent = setup(client)
    live = client.get(f"/agents/{agent['id']}").json()["live_version_id"]
    res = client.post(f"/agents/{agent['id']}/evals", json={"candidate_version_id": live})
    assert res.status_code == 409 and "already live" in res.json()["detail"]
    res = client.post(
        f"/agents/{agent['id']}/evals", json={"candidate_version_id": "ver_000000000000"}
    )
    assert res.status_code == 404


def test_demo_sessions_are_capped_on_evals(client, caller):
    caller.act_as(project=caller.principal.workspace, role="demo")
    agent = setup(client)
    v2 = new_version(client, agent["id"], BETTER_PROMPT)
    body = {"candidate_version_id": v2["id"]}
    for _ in range(3):
        assert client.post(f"/agents/{agent['id']}/evals", json=body).status_code == 202
    res = client.post(f"/agents/{agent['id']}/evals", json=body)
    assert res.status_code == 429


# ---------------------------------------------------------------- promote and roll back


def test_promote_after_a_pass_then_roll_back(client):
    agent = setup(client)
    aid = agent["id"]
    v2 = new_version(client, aid, BETTER_PROMPT)
    ev = eval_of(client, aid, v2["id"])

    res = client.post(f"/agents/{aid}/promote", json={"eval_id": ev["id"]})
    assert res.status_code == 200, res.text
    assert (res.json()["from_version"], res.json()["to_version"]) == (1, 2)
    assert client.get(f"/agents/{aid}").json()["live_version"] == 2
    # New runs use the new live version.
    assert run(client, aid)["version"] == 2

    assert client.get(f"/agents/{aid}").json()["rollback_version"] == 1
    url = f"/agents/{aid}/rollback"
    stale = client.post(url, json={"expected_live_version_id": agent["live_version_id"]})
    assert stale.status_code == 409
    res = client.post(url, json={"expected_live_version_id": v2["id"]})
    assert res.status_code == 200 and res.json()["to_version"] == 1
    assert client.get(f"/agents/{aid}").json()["rollback_version"] is None
    assert client.get(f"/agents/{aid}").json()["live_version"] == 1
    # v1 was never promoted over anything: nothing further to undo.
    assert client.post(f"/agents/{aid}/rollback").status_code == 409

    history = client.get(f"/agents/{aid}/promotions").json()["promotions"]
    assert [(p["kind"], p["from_version"], p["to_version"]) for p in history] == [
        ("rollback", 2, 1),
        ("promote", 1, 2),
    ]


def test_a_failed_gate_blocks_promotion(client):
    agent = setup(client)
    v2 = new_version(client, agent["id"], BROKEN_PROMPT)
    ev = eval_of(client, agent["id"], v2["id"])
    res = client.post(f"/agents/{agent['id']}/promote", json={"eval_id": ev["id"]})
    assert res.status_code == 409 and "gate failed" in res.json()["detail"]
    assert client.get(f"/agents/{agent['id']}").json()["live_version"] == 1


def test_a_stale_eval_cannot_promote(client):
    """Two candidates both pass against v1. Promoting one makes the other's eval stale."""
    agent = setup(client)
    aid = agent["id"]
    v2 = new_version(client, aid, BETTER_PROMPT)
    v3 = new_version(client, aid, BETTER_PROMPT + "\nBe polite.")
    ev2, ev3 = eval_of(client, aid, v2["id"]), eval_of(client, aid, v3["id"])
    assert client.post(f"/agents/{aid}/promote", json={"eval_id": ev2["id"]}).status_code == 200
    res = client.post(f"/agents/{aid}/promote", json={"eval_id": ev3["id"]})
    assert res.status_code == 409 and "changed" in res.json()["detail"]
    assert client.get(f"/evals/{ev3['id']}").json()["promotable"] is False


# ---------------------------------------------------------------- metrics


def test_metrics_per_version(client):
    agent = setup(client)
    aid = agent["id"]
    run(client, aid)
    run(client, aid, "The printer is offline.")
    v2 = new_version(client, aid, BETTER_PROMPT)
    ev = eval_of(client, aid, v2["id"])
    client.post(f"/agents/{aid}/promote", json={"eval_id": ev["id"]})
    run(client, aid)

    rows = client.get("/metrics").json()["versions"]
    by_version = {r["version"]: r for r in rows}
    # Eval runs are excluded: v2 has exactly the one real run.
    assert by_version[1]["runs"] == 2 and by_version[2]["runs"] == 1
    assert by_version[2]["is_live"] is True and by_version[1]["is_live"] is False
    assert by_version[1]["success_rate"] == 1.0
    assert by_version[1]["p50_ms"] is not None and by_version[1]["avg_tokens"] > 0
    assert by_version[1]["cost_usd"] == 0


def test_metrics_report_unknown_cost(client):
    use_model(client, FakeModelClient())
    body = {"name": "U", "slug": "u", "system_prompt": "p", "model": "fake-unpriced"}
    agent = client.post("/agents", json=body).json()
    run(client, agent["id"])
    [row] = client.get("/metrics").json()["versions"]
    assert row["cost_usd"] is None


# ---------------------------------------------------------------- approval and units


def test_tool_spans_record_the_approval_decision(client):
    agent = setup(client)
    tool = next(s for s in run(client, agent["id"])["spans"] if s["kind"] == "tool")
    assert tool["attrs"] == {"risk": "low", "approval": "auto"}


def test_score_and_gate_units():
    from app.runtime.triage import parse_triage
    from tests.test_runs_api import VALID

    ok = {"status": "succeeded", "output": parse_triage(VALID).model_dump()}
    assert score_case({"category": "network"}, ok).value == 1
    assert not score_case({"category": "access"}, ok).detail["checks"]["category_match"]
    failed = {"status": "failed", "output": None}
    assert score_case({"category": "network"}, failed).value == 0

    one, zero = Score(Decimal(1), {}), Score(Decimal(0), {})
    tie = gate([Comparison("a", candidate=[one] * 3, baseline=[one] * 3)])
    assert tie.verdict == "pass"
    worse = gate(
        [
            Comparison("a", candidate=[zero] * 3, baseline=[one] * 3),
            Comparison("b", candidate=[one] * 3, baseline=[zero] * 3),
        ]
    )
    assert worse.candidate == worse.baseline
    assert worse.verdict == "fail"
    assert worse.reasons[0].startswith("Regressed: a (baseline 3/3, candidate 0/3)")
    assert worse.reasons[-1].startswith("Improved: b")


def test_active_run_cannot_be_snapshotted(client):
    aid = setup(client)["id"]
    rid = client.post(f"/agents/{aid}/runs", json={"ticket": "vpn"}).json()["id"]
    response = client.post(
        f"/agents/{aid}/cases", json={"run_id": rid, "expected_category": "network"}
    )
    assert response.status_code == 409


def test_saved_case_replays_snapshot_on_both_sides_even_after_source_deletion(client, monkeypatch):
    from dataclasses import replace

    from app.tools import REGISTRY
    from tests.test_durability import sql

    aid = setup(client)["id"]
    source = run(client, aid)
    saved = client.post(
        f"/agents/{aid}/cases", json={"run_id": source["id"], "expected_category": "network"}
    ).json()
    sql(client, "DELETE FROM runs WHERE id = %s", source["id"])
    calls = []
    tool = REGISTRY["search_runbooks"]

    def changed(args):
        calls.append(args)
        return {"results": []}

    monkeypatch.setitem(REGISTRY, "search_runbooks", replace(tool, fn=changed))
    ev = eval_of(client, aid, new_version(client, aid, BETTER_PROMPT)["id"])
    assert len(calls) == 6 * len(SAMPLE_CASES)
    row = next(r for r in ev["results"] if r["case_id"] == saved["id"])
    for side in ("candidate", "baseline"):
        detail = client.get("/runs/" + row[side + "_run_id"]).json()
        span = detail["spans"][2]
        assert span["attrs"]["case_replay"]
        assert span["output"] == source["spans"][2]["output"]


def test_unrecorded_low_risk_reads_run_live_and_are_reported_not_blocking(client):
    from tests.test_runs_api import VALID, Scripted, text_turn

    aid = setup(client)["id"]
    use_model(client, Scripted(text_turn(VALID)))
    source = run(client, aid)  # answered without a search: nothing recorded
    saved = client.post(
        f"/agents/{aid}/cases", json={"run_id": source["id"], "expected_category": "network"}
    ).json()
    use_model(client, FakeModelClient())
    ev = eval_of(client, aid, new_version(client, aid, BETTER_PROMPT)["id"])
    row = next(r for r in ev["results"] if r["case_id"] == saved["id"])
    detail = client.get("/runs/" + row["candidate_run_id"]).json()
    assert detail["status"] == "succeeded"
    (search,) = [s for s in detail["spans"] if s["name"] == "tool.search_runbooks"]
    assert search["attrs"]["replay"] == "live_fallback" and search["status"] == "ok"
    assert row["candidate_detail"]["replay_fallbacks"] == ["search_runbooks"]
    assert any(r.startswith("Ran live (no matching recording) on candidate") for r in ev["reasons"])
    assert not any("replay mismatch" in r for r in ev["reasons"])


def test_correct_category_alone_does_not_pass_invalid_schema():
    score = score_case(
        {"category": "network"}, {"status": "succeeded", "output": {"category": "network"}}
    )
    assert score.value == 0
    assert score.detail["checks"] == {"category_match": True, "schema_valid": False}


def test_required_tool_needs_a_successful_result_and_forbidden_attempt_blocks_tied_gate(client):
    from tests.test_runs_api import VALID, text_turn, tool_turn

    aid = setup(client)["id"]
    source = run(client, aid)
    rules = {
        "run_id": source["id"],
        "expected_category": "network",
        "must_call": ["search_runbooks"],
        "must_not_call": ["reset_password"],
    }
    assert (
        client.post(
            f"/agents/{aid}/cases", json={**rules, "must_call": ["reset_password"]}
        ).status_code
        == 422
    )
    assert (
        client.post(f"/agents/{aid}/cases", json={**rules, "must_call": ["another"]}).status_code
        == 409
    )
    saved = client.post(f"/agents/{aid}/cases", json=rules).json()
    candidate = new_version(client, aid, BETTER_PROMPT)
    passing = eval_of(client, aid, candidate["id"])
    assert passing["verdict"] == "pass"
    row = next(r for r in passing["results"] if r["case_id"] == saved["id"])
    assert row["candidate_detail"]["checks"] == {
        "category_match": True,
        "schema_valid": True,
        "must_call": True,
        "must_not_call": True,
    }

    class ForbiddenRequest:
        async def generate(self, **kwargs):
            if len(kwargs["messages"]) == 1:
                return tool_turn("reset_password", {})
            return text_turn(VALID)

    use_model(client, ForbiddenRequest())
    ev = eval_of(client, aid, candidate["id"], use_cache=False)
    assert ev["candidate_score"] == ev["baseline_score"]
    assert ev["verdict"] == "fail" and not ev["promotable"]
    assert ev["reasons"][0].startswith("Forbidden tool requested")
    row = next(r for r in ev["results"] if r["case_id"] == saved["id"])
    assert row["candidate_detail"]["forbidden_tools"] == ["reset_password"]
    assert row["candidate_detail"]["missing_tools"] == ["search_runbooks"]


def test_removing_runbook_instruction_regresses_even_with_correct_categories(client):
    aid = setup(client)["id"]
    candidate = new_version(
        client,
        aid,
        SYSTEM_PROMPT.replace(
            "Search the runbooks before you answer, and cite the runbook you used.", ""
        ),
    )
    ev = eval_of(client, aid, candidate["id"])
    assert ev["verdict"] == "fail" and ev["baseline_score"] == 1 and ev["candidate_score"] == 0
    for case in ev["results"]:
        assert case["candidate_detail"]["checks"] == {
            "schema_valid": True,
            "category_match": True,
            "must_call": False,
        }


def test_used_eval_cannot_promote_again_after_rollback(client):
    agent = setup(client)
    aid = agent["id"]
    candidate = new_version(client, aid, BETTER_PROMPT)
    evaluation = eval_of(client, aid, candidate["id"])
    assert not evaluation["promotion_used"] and evaluation["promotable"]
    promote_url = f"/agents/{aid}/promote"
    body = {"eval_id": evaluation["id"]}
    assert client.post(promote_url, json=body).is_success
    assert client.post(f"/agents/{aid}/rollback").is_success
    old = client.get(f"/evals/{evaluation['id']}").json()
    assert old["promotion_used"] and not old["promotable"]
    rejected = client.post(promote_url, json=body)
    assert rejected.status_code == 409 and "already used" in rejected.json()["detail"]
    summary = client.get(f"/agents/{aid}/evals").json()["evals"][0]
    assert summary["promotion_used"] and not summary["promotable"]
    fresh = eval_of(client, aid, candidate["id"])
    assert fresh["promotable"] and not fresh["promotion_used"]
    assert client.post(promote_url, json={"eval_id": fresh["id"]}).is_success
