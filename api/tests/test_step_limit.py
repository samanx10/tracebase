import pytest

from tests.conftest import drain
from tests.test_durability import sql, start
from tests.test_runs_api import VALID, Scripted, text_turn, tool_turn, use_model


@pytest.mark.parametrize(
    "tool,args",
    [
        ("search_runbooks", {"query": "vpn"}),
        ("reset_password", {"user": "pat@acme.test"}),
    ],
)
def test_final_step_never_executes_tool_or_requests_approval(client, tool, args):
    agent = client.post(
        "/agents",
        json={
            "name": "Limit",
            "slug": "limit",
            "model": "fake-triage",
            "system_prompt": "p",
            "tools": [tool],
            "max_steps": 1,
        },
    ).json()
    model = Scripted(tool_turn(tool, args), text_turn(VALID))
    use_model(client, model)
    rid = start(client, agent["id"])
    assert drain(client) == 1
    result = client.get(f"/runs/{rid}").json()
    assert result["status"] == "failed" and result["error_code"] == "max_steps_exceeded"
    assert model.calls == 1
    assert not result["approvals"]
    assert not sql(client, "SELECT * FROM tool_executions WHERE run_id=%s", rid)
    assert not [span for span in result["spans"] if span["kind"] == "tool"]


def test_invalid_final_step_reports_output_failure(client):
    agent = client.post(
        "/agents",
        json={
            "name": "Limit",
            "slug": "limit",
            "model": "fake-triage",
            "system_prompt": "p",
            "tools": [],
            "max_steps": 1,
        },
    ).json()
    model = Scripted(text_turn("bad json"), text_turn(VALID))
    use_model(client, model)
    rid = start(client, agent["id"])
    drain(client)
    assert client.get(f"/runs/{rid}").json()["error_code"] == "invalid_output"
    assert model.calls == 1
