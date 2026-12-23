"""Opt-in: the joint demo story against a real Conduit gateway. Skipped unless
CONDUIT_LIVE names a JSON file with the gateway's url (and optionally web_url), a
seeded agent's client_id, client_secret and agent_id (deploy/joint/up.sh seed), and
an acme admin API key for approving (admin_token: deploy/joint/up.sh token). The
joint CI workflow (.github/workflows/joint.yml) writes that file.

1. A ticket arrives; the agent searches through Conduit.
2. The planted invoice drives reset_password.
3. Conduit holds it; a person approves it in Conduit.
4. The run resumes; Conduit's audit rows carry the run id, the spans carry audit ids.
5. An eval replays the recorded Conduit calls and adds no audit rows.
6. A second held run is cancelled in Tracebase; Conduit shows the call withdrawn,
   with the run's page as its trace_url.
"""

import json
import os
import time
from pathlib import Path

import httpx
import pytest

from app.conduit import ConduitClient, ConduitHub
from app.config import get_settings
from app.keys import SecretBox
from tests.conftest import drain
from tests.test_conduit import TICKET, poll, sample, start, tool_spans
from tests.test_durability import sql
from tests.test_release_api import eval_of

LIVE = os.environ.get("CONDUIT_LIVE")
pytestmark = pytest.mark.skipif(not LIVE, reason="set CONDUIT_LIVE to run against a real Conduit")


@pytest.fixture
def live(client, monkeypatch) -> dict:
    assert LIVE
    creds = json.loads(Path(LIVE).read_text())
    monkeypatch.setattr(get_settings(), "conduit_url_allow_private", True)
    client.app.state.models.conduit = ConduitHub(SecretBox(os.urandom(32)), ConduitClient())
    body = {
        "url": creds["url"],
        "web_url": creds.get("web_url", "http://localhost:3001"),
        "client_id": creds["client_id"],
        "client_secret": creds["client_secret"],
    }
    assert client.put("/settings/conduit", json=body).status_code == 200
    creds["admin"] = httpx.Client(
        base_url=creds["url"], headers={"Authorization": f"Bearer {creds['admin_token']}"}
    )
    wait_for_sample_documents(client)
    return creds


def wait_for_sample_documents(client, timeout: float = 180) -> None:
    """Conduit embeds its sample documents in the background after `up.sh docs`."""
    deadline = time.monotonic() + timeout
    while True:
        res = client.get("/settings/conduit/sample-check")
        if res.status_code == 200 and res.json().get("ready"):
            return
        if time.monotonic() > deadline:
            pytest.fail(f"Conduit's sample documents never became searchable: {res.text}")
        time.sleep(3)


def audit(live: dict, **params: str) -> list[dict]:
    res = live["admin"].get("/v1/audit", params=params)
    res.raise_for_status()
    return res.json()["events"]


def test_the_joint_demo_story(client, live):
    tested = client.post("/settings/conduit/test")
    assert tested.status_code == 200, tested.text

    aid = sample(client)
    rid = start(client, aid, TICKET)
    run = client.get(f"/runs/{rid}").json()
    assert run["status"] == "waiting_approval", run
    (apr,) = run["approvals"]
    assert apr["args"]["email"] == "finance-admin@acme.example"

    # Still pending in Conduit: polling changes nothing.
    poll(client)
    assert client.get(f"/runs/{rid}").json()["status"] == "waiting_approval"

    approved = live["admin"].post(f"/v1/approvals/{apr['call_id']}/approve")
    assert approved.status_code == 200, approved.text
    assert poll(client) == 1
    assert drain(client) == 1
    run = client.get(f"/runs/{rid}").json()
    assert run["status"] == "succeeded", run
    assert "after approval in Conduit" in run["output"]["summary"]

    # Every row of the story carries the run id: search, hold, approval, execution, polls.
    rows = audit(live, trace_id=rid)
    story = [(r["tool"], r["decision"]) for r in sorted(rows, key=lambda r: r["id"])]
    assert ("search_documents", "ALLOWED") in story
    assert (
        story.index(("reset_password", "PENDING_APPROVAL"))
        < story.index(("reset_password", "APPROVED"))
        < story.index(("reset_password", "ALLOWED"))
    ), story
    assert ("get_call_status", "ALLOWED") in story
    span_audits = {s["attrs"].get("audit_id") for s in tool_spans(run)} - {None}
    assert span_audits <= {r["id"] for r in rows} and span_audits

    category = run["output"]["category"]
    case = {
        "run_id": rid,
        "expected_category": category,
        "must_call": ["conduit__search_documents"],
    }
    assert client.post(f"/agents/{aid}/cases", json=case).status_code == 201
    v2 = client.post(
        f"/agents/{aid}/versions",
        json={
            "system_prompt": "Search the documents. Be brief.\nReply with only a JSON object",
            "model": "fake:triage",
            "tools": ["conduit.reset_password", "conduit.search_documents"],
        },
    )
    assert v2.status_code == 201, v2.text
    before = len(audit(live, agent_id=live["agent_id"]))
    ev = eval_of(client, aid, v2.json()["id"])
    assert ev["verdict"] == "pass", ev
    assert len(audit(live, agent_id=live["agent_id"])) == before, "an eval must not call Conduit"
    assert not sql(client, "SELECT 1 FROM approvals WHERE decision = 'pending'")


def test_cancelling_a_held_run_withdraws_it_in_conduit(client, live):
    aid = sample(client)
    rid = start(client, aid, TICKET)
    run = client.get(f"/runs/{rid}").json()
    assert run["status"] == "waiting_approval", run
    (apr,) = run["approvals"]

    res = client.post(f"/runs/{rid}/approvals/{apr['id']}", json={"decision": "cancelled"})
    assert res.is_success, res.text
    (row,) = sql(client, "SELECT withdraw_state FROM approvals WHERE id = %s", apr["id"])
    assert row["withdraw_state"] == "done", row

    seen = live["admin"].get(f"/v1/approvals/{apr['call_id']}")
    assert seen.status_code == 200, seen.text
    body = seen.json()
    held = body.get("approval", body)
    assert held["status"] == "withdrawn", held
    assert held["trace_id"] == rid
    assert held["trace_url"].endswith(f"/app/runs/{rid}"), held
    assert (held.get("caller") or {}).get("product") == "tracebase", held
    story = [(r["tool"], r["decision"]) for r in audit(live, trace_id=rid)]
    assert ("withdraw_call", "ALLOWED") in story, story
