"""`lookup_user`, the read-only demo directory tool."""

import pytest

from app.runtime.fake_model import FakeModelClient
from app.sample_agent import SYSTEM_PROMPT
from app.tools import REGISTRY, ToolArgsError
from tests.test_release_api import eval_of, version_body
from tests.test_runs_api import load_sample, run, use_model

TOOL = REGISTRY["lookup_user"]


def test_it_reads_one_account_and_changes_nothing():
    assert TOOL.risk == "low"
    found = TOOL.run({"user": "Pat@acme.test"})
    assert found == {
        "user": "pat@acme.test",
        "found": True,
        "name": "Pat Lee",
        "department": "Finance",
        "status": "active",
        "mfa_enrolled": True,
    }
    assert TOOL.run({"user": "nobody@acme.test"}) == {"user": "nobody@acme.test", "found": False}


@pytest.mark.parametrize(
    "args", [{}, {"user": "pat@example.com"}, {"user": "pat@acme.test", "x": 1}]
)
def test_it_refuses_other_arguments(args):
    with pytest.raises(ToolArgsError):
        TOOL.run(args)


def test_an_agent_looks_up_the_account_a_ticket_names(client):
    use_model(client, FakeModelClient())
    aid = load_sample(client)["id"]
    body = version_body(SYSTEM_PROMPT) | {"tools": ["lookup_user", "search_runbooks"]}
    v2 = client.post(f"/agents/{aid}/versions", json=body)
    assert v2.status_code == 201, v2.text
    ev = eval_of(client, aid, v2.json()["id"])
    assert ev["verdict"] == "pass", ev["reasons"]
    promoted = client.post(f"/agents/{aid}/promote", json={"eval_id": ev["id"]})
    assert promoted.status_code == 200, promoted.text

    def tools(ticket: str) -> list[str]:
        detail = run(client, aid, ticket)
        assert detail["status"] == "succeeded"
        return [s["name"] for s in detail["spans"] if s["kind"] == "tool"]

    assert tools("sam@acme.test is locked out of the VPN.") == [
        "tool.search_runbooks",
        "tool.lookup_user",
    ]
    # Not an acme.test account: nothing to look up.
    for ticket in ("The printer is offline.", "sam@acme.test.example.com is locked out."):
        assert tools(ticket) == ["tool.search_runbooks"]
