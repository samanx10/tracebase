"""End to end through HTTP and Postgres: load the sample agent, run it, read the trace.

POST only queues a run; `drain` executes the queue the way a worker does, so a run is
finished when the test reads it.
"""

from collections.abc import Sequence

import pytest

from app.runtime.fake_model import FakeModelClient
from app.runtime.model import (
    Message,
    ModelError,
    ModelRouter,
    ModelTurn,
    ToolCall,
    ToolSpec,
    Usage,
)
from app.sample_agent import SAMPLE_TICKET
from tests.conftest import drain

VALID = (
    '{"category": "network", "priority": "P2", "runbook_id": "rb_vpn_auth",'
    ' "summary": "VPN auth failure.", "action": "resolve"}'
)


def load_sample(client) -> dict:
    res = client.post("/agents/sample")
    assert res.status_code in (200, 201), res.text
    return res.json()


def run(client, agent_id: str, ticket: str = SAMPLE_TICKET) -> dict:
    res = client.post(f"/agents/{agent_id}/runs", json={"ticket": ticket})
    assert res.status_code == 202, res.text
    assert client.get(f"/runs/{res.json()['id']}").json()["status"] == "queued"
    drain(client)
    detail = client.get(f"/runs/{res.json()['id']}")
    assert detail.status_code == 200, detail.text
    return detail.json()


class Scripted:
    """A model client that plays back a fixed list of turns (and repeats the last)."""

    def __init__(self, *turns: ModelTurn | Exception):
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
        if isinstance(turn, Exception):
            raise turn
        return turn


def text_turn(text: str) -> ModelTurn:
    return ModelTurn(text=text, tool_calls=(), usage=Usage(10, 5), model="fake-triage")


def tool_turn(name: str, args: dict) -> ModelTurn:
    return ModelTurn(
        text=None, tool_calls=(ToolCall("c1", name, args),), usage=Usage(10, 5), model="fake-triage"
    )


def use_model(client, model_client) -> None:
    client.app.state.models = ModelRouter({"fake": model_client})


# ---------------------------------------------------------------- happy path


def test_sample_agent_runs_and_produces_a_full_trace(client):
    agent = load_sample(client)
    assert agent["slug"] == "it-triage" and agent["live_version"] == 1
    assert agent["model"] == "fake:triage" and agent["tools"] == ["search_runbooks"]

    result = run(client, agent["id"])

    assert result["status"] == "succeeded", result
    assert result["output"] == {
        "category": "network",
        "priority": "P2",
        "runbook_id": "rb_vpn_auth",
        "summary": "Matches runbook rb_vpn_auth: VPN: authentication failed.",
        "action": "resolve",
    }
    spans = result["spans"]
    assert [(s["seq"], s["kind"], s["name"]) for s in spans] == [
        (0, "agent", "agent.run"),
        (1, "llm", "llm.fake"),
        (2, "tool", "tool.search_runbooks"),
        (3, "llm", "llm.fake"),
    ]
    root = spans[0]
    assert all(s["parent_id"] == root["id"] for s in spans[1:])
    assert all(s["status"] == "ok" and s["duration_ms"] is not None for s in spans)
    assert spans[2]["output"]["results"][0]["id"] == "rb_vpn_auth"
    assert [s["offset_ms"] for s in spans] == sorted(s["offset_ms"] for s in spans)

    llm = [s for s in spans if s["kind"] == "llm"]
    assert result["input_tokens"] == sum(s["input_tokens"] for s in llm) > 0
    assert result["output_tokens"] == sum(s["output_tokens"] for s in llm) > 0
    assert root["input_tokens"] == result["input_tokens"]
    # A JSON number (clients do math on it), zero for fake-triage, not unknown.
    assert result["cost_usd"] == 0 and isinstance(result["cost_usd"], float)
    assert all(isinstance(s["cost_usd"], float) for s in llm)
    assert result["duration_ms"] is not None and result["finished_at"] is not None


def test_sample_agent_is_idempotent(client):
    first = client.post("/agents/sample")
    second = client.post("/agents/sample")
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]
    assert len(client.get("/agents").json()["agents"]) == 1


def test_agent_detail_lists_versions_and_runs_list_filters_by_agent(client):
    agent = load_sample(client)
    run(client, agent["id"])
    detail = client.get(f"/agents/{agent['id']}").json()
    assert [v["number"] for v in detail["versions"]] == [1]
    assert len(detail["versions"][0]["content_hash"]) == 64
    assert detail["run_count"] == 1

    runs = client.get("/runs", params={"agent_id": agent["id"]}).json()["runs"]
    assert len(runs) == 1 and runs[0]["agent_slug"] == "it-triage" and runs[0]["version"] == 1


# ---------------------------------------------------------------- scoping and caps


def test_requests_without_a_project_are_refused(client, caller):
    caller.act_as(project=None)
    assert client.get("/agents").status_code == 403


def test_another_project_cannot_see_or_run_my_agent(client, caller):
    agent = load_sample(client)
    mine = run(client, agent["id"])
    caller.act_as(project="prj_someone_else")
    assert client.get("/agents").json()["agents"] == []
    assert client.get(f"/runs/{mine['id']}").status_code == 404
    assert client.get("/runs").json()["runs"] == []
    assert client.post(f"/agents/{agent['id']}/runs", json={"ticket": "x"}).status_code == 404


def test_demo_sessions_are_capped(client, caller):
    caller.act_as(project=caller.principal.workspace, role="demo")
    agent = load_sample(client)
    for _ in range(5):
        assert (
            client.post(f"/agents/{agent['id']}/runs", json={"ticket": "printer"}).status_code
            == 202
        )
    capped = client.post(f"/agents/{agent['id']}/runs", json={"ticket": "printer"})
    assert capped.status_code == 429
    assert "limited to 5 runs" in capped.json()["detail"]


def test_invalid_requests_are_rejected(client):
    agent = load_sample(client)
    assert client.post(f"/agents/{agent['id']}/runs", json={"ticket": ""}).status_code == 422
    assert client.get("/runs/not-a-run-id").status_code == 422
    bad_tool = {
        "name": "X",
        "slug": "x",
        "system_prompt": "p",
        "model": "fake-triage",
        "tools": ["rm_rf"],
    }
    assert client.post("/agents", json=bad_tool).status_code == 422
    dup = {"name": "Dup", "slug": "it-triage", "system_prompt": "p", "model": "fake-triage"}
    assert client.post("/agents", json=dup).status_code == 409


# ---------------------------------------------------------------- failure paths


def test_invalid_answer_gets_one_retry_then_succeeds(client):
    use_model(client, Scripted(text_turn("not json at all"), text_turn(VALID)))
    result = run(client, load_sample(client)["id"])
    assert result["status"] == "succeeded"
    assert [s["kind"] for s in result["spans"]] == ["agent", "llm", "llm"]


def test_invalid_answer_twice_fails_the_run(client):
    use_model(client, Scripted(text_turn('{"category": "network"}')))
    result = run(client, load_sample(client)["id"])
    assert result["status"] == "failed" and result["error_code"] == "invalid_output"
    assert "priority" in result["error_message"]
    assert result["spans"][0]["status"] == "error"


def test_a_model_that_never_answers_hits_max_steps(client):
    use_model(client, Scripted(tool_turn("search_runbooks", {"query": "vpn"})))
    result = run(client, load_sample(client)["id"])
    assert result["status"] == "failed" and result["error_code"] == "max_steps_exceeded"
    kinds = [s["kind"] for s in result["spans"]]
    assert kinds.count("llm") == 6 and kinds.count("tool") == 5


def test_model_errors_fail_the_run_with_the_reason(client, monkeypatch):
    from app.config import get_settings

    # Retries exhausted: the reason ends up on the run (retries: test_run_control.py).
    monkeypatch.setattr(get_settings(), "run_max_retries", 0)
    use_model(client, Scripted(ModelError("quota exhausted")))
    result = run(client, load_sample(client)["id"])
    assert result["status"] == "failed" and result["error_code"] == "model_error"
    assert result["spans"][1]["status"] == "error"
    assert "quota exhausted" in result["spans"][1]["attrs"]["error"]


def test_a_tool_the_version_lacks_is_refused_not_executed(client):
    use_model(
        client,
        Scripted(tool_turn("reset_password", {"user": "cfo@acme.test"}), text_turn(VALID)),
    )
    result = run(client, load_sample(client)["id"])
    assert result["status"] == "succeeded"
    tool = result["spans"][2]
    assert tool["name"] == "tool.reset_password" and tool["status"] == "error"
    assert tool["output"] == {"error": "tool_not_available", "tool": "reset_password"}


def test_bad_tool_arguments_go_back_to_the_model(client):
    use_model(client, Scripted(tool_turn("search_runbooks", {"query": ""}), text_turn(VALID)))
    result = run(client, load_sample(client)["id"])
    assert result["status"] == "succeeded"
    assert result["spans"][2]["output"]["error"] == "invalid_args"


@pytest.mark.parametrize(
    "model,code",
    [
        # Legacy gemini-* resolves to the user's Gemini key when no GCP project is set.
        ("gemini-test", "model_key_missing"),
        ("vertex:gemini-test", "model_unavailable"),
    ],
)
def test_unconfigured_model_fails_clearly(client, model, code, no_preflight):
    body = {"name": "G", "slug": "g", "system_prompt": "p", "model": model, "tools": []}
    agent = client.post("/agents", json=body).json()
    result = run(client, agent["id"])
    assert result["status"] == "failed" and result["error_code"] == code
    assert result["spans"][0]["attrs"]["error_code"] == code
    assert [s["kind"] for s in result["spans"]] == ["agent"]  # no model turn was spent


def test_unpriced_model_reports_unknown_cost_not_zero(client):
    use_model(client, FakeModelClient())
    body = {
        "name": "U",
        "slug": "u",
        "system_prompt": "p",
        "model": "fake-unpriced",
        "tools": ["search_runbooks"],
    }
    agent = client.post("/agents", json=body).json()
    result = run(client, agent["id"])
    assert result["status"] == "succeeded"
    assert result["cost_usd"] is None
    assert all(s["cost_usd"] is None for s in result["spans"])
    assert result["spans"][1]["attrs"]["price_known"] is False


def test_a_finished_run_is_not_run_again(client):
    agent = load_sample(client)
    first = run(client, agent["id"])
    assert drain(client) == 0
    again = client.get(f"/runs/{first['id']}").json()
    assert len(again["spans"]) == len(first["spans"])
    assert again["finished_at"] == first["finished_at"]


def test_ttft_persisted_on_measured_turns(client):
    from dataclasses import replace

    use_model(client, Scripted(replace(text_turn(VALID), ttft_ms=123)))
    detail = run(client, load_sample(client)["id"])
    assert detail["spans"][1]["attrs"]["ttft_ms"] == 123
