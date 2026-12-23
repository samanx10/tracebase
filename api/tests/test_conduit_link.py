"""The Conduit link (Phase 8, W9) against the stand-in gateway: paste-and-save with a
test first, honest health, withdraw on cancel, disconnect, fast resume, bounded
polling, retries by risk, per-agent identities, tool-spec hashing and drift, and
the sample checks."""

import asyncio
import json
import os
import time
from typing import Any

import httpx
from psycopg.types.json import Jsonb

from app.conduit import ConduitClient, ConduitHub, holds
from app.keys import SecretBox
from app.runtime.evals import cache_key
from tests.conftest import drain
from tests.test_conduit import (  # noqa: F401  (fake is a fixture)
    SECRET,
    TICKET,
    FakeConduit,
    fake_conduit,
    hold,
    isolated_holds,
    poll,
    sample,
    start,
    tool_spans,
)
from tests.test_durability import sql


def settings_body(fake: FakeConduit, **over: Any) -> dict[str, Any]:
    return {
        "url": fake.url,
        "web_url": "http://localhost:3001",
        "client_id": "agent-1",
        "client_secret": SECRET,
        **over,
    }


# ---------------------------------------------------------------- paste, save, health


def test_save_keeps_the_secret_when_left_out_and_strips_mcp(client, fake):
    res = client.put(
        "/settings/conduit",
        json=settings_body(fake, url=fake.url + "/mcp", client_secret=None, web_url=""),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["url"] == fake.url and "Removed /mcp" in body["notice"]
    assert body["web_url"] is None and body["secret_last4"] == SECRET[-4:]
    assert body["health"]["state"] == "ok" and len(body["tools"]) == 2
    # A new client id needs its own secret.
    res = client.put(
        "/settings/conduit", json=settings_body(fake, client_id="agent-2", client_secret=None)
    )
    assert res.status_code == 422 and res.json()["field"] == "client_secret"
    # Other paths and queries are refused, naming the field.
    res = client.put("/settings/conduit", json=settings_body(fake, url=fake.url + "/api"))
    assert res.status_code == 422 and res.json()["field"] == "url"
    res = client.put("/settings/conduit", json=settings_body(fake, web_url="ftp://x"))
    assert res.status_code == 422 and res.json()["field"] == "web_url"
    events = sql(client, "SELECT action, detail FROM settings_events ORDER BY id")
    assert events[-1]["action"] == "conduit.set" and events[-1]["detail"]["secret"] == "kept"
    assert SECRET not in json.dumps(events)


def test_a_new_gateway_url_needs_the_secret_again(client, fake):
    """Keeping the stored secret must never send it to another host: the save tests
    the new URL with the credentials before anything is stored."""
    other = fake.url.replace("localhost", "127.0.0.1")
    assert other != fake.url
    asked = fake.token_requests
    res = client.put("/settings/conduit", json=settings_body(fake, url=other, client_secret=None))
    assert res.status_code == 422, res.text
    assert res.json()["code"] == "secret_required" and res.json()["field"] == "client_secret"
    assert "gateway URL" in res.json()["detail"]
    assert fake.token_requests == asked  # nothing was sent anywhere
    assert client.get("/settings/conduit").json()["url"] == fake.url
    # The same for an agent's own identity, and with the secret pasted it saves.
    aid = sample(client)
    body = settings_body(fake, client_id="agent-2")
    assert client.put(f"/agents/{aid}/conduit", json=body).is_success
    res = client.put(f"/agents/{aid}/conduit", json={**body, "url": other, "client_secret": None})
    assert res.status_code == 422 and res.json()["code"] == "secret_required"
    res = client.put("/settings/conduit", json=settings_body(fake, url=other, save_anyway=True))
    assert res.status_code == 200 and res.json()["url"] == other


def test_who_calls_conduit_cant_change_while_its_holds_are_pending(client, fake):
    aid, rid = hold(client, fake)
    # Another client ID, or another gateway, for the workspace connection.
    for over in ({"client_id": "agent-2"}, {"url": fake.url.replace("localhost", "127.0.0.1")}):
        res = client.put("/settings/conduit", json=settings_body(fake, **over))
        assert res.status_code == 409, res.text
        assert res.json()["code"] == "conduit_holds_pending" and res.json()["held_runs"] == 1
    # The agent getting its own identity: its hold was made through the workspace's.
    res = client.put(f"/agents/{aid}/conduit", json=settings_body(fake, client_id="agent-2"))
    assert res.status_code == 409 and res.json()["held_runs"] == 1
    # The same identity can still be saved again (a new web URL, say).
    res = client.put("/settings/conduit", json=settings_body(fake, web_url="http://localhost:3005"))
    assert res.status_code == 200, res.text
    # Once the hold is resolved, the change goes through.
    cancel(client, rid)
    assert client.put("/settings/conduit", json=settings_body(fake, client_id="agent-2")).is_success
    assert client.put(
        f"/agents/{aid}/conduit", json=settings_body(fake, client_id="agent-3")
    ).is_success


def test_secret_is_required_for_a_first_connection(client, httpserver, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "conduit_url_allow_private", True)
    client.app.state.models.conduit = ConduitHub(SecretBox(os.urandom(32)), ConduitClient())
    fake = FakeConduit(httpserver)
    res = client.put("/settings/conduit", json=settings_body(fake, client_secret=None))
    assert res.status_code == 422 and res.json()["code"] == "secret_required"


def test_a_token_404_says_it_is_not_a_gateway(client, fake, httpserver):
    res = client.put("/settings/conduit", json=settings_body(fake, url="http://127.0.0.1:9"))
    assert res.status_code == 502 and res.json()["code"] == "conduit_unreachable"
    assert res.json()["field"] == "url" and res.json()["can_save_anyway"]
    # A server that isn't a gateway: like pasting the web app's URL.
    httpserver.clear()
    httpserver.expect_request("/oauth/token").respond_with_data("Not Found", status=404)
    res = client.put("/settings/conduit", json=settings_body(fake))
    assert res.status_code == 422 and res.json()["code"] == "conduit_not_gateway"
    assert "doesn't look like a Conduit gateway" in res.json()["detail"]


def test_a_revoked_agent_turns_health_red_after_the_next_call(client, fake):
    aid = sample(client)
    fake.hits = []
    start(client, aid)
    assert client.get("/settings/conduit").json()["health"]["state"] == "ok"
    fake.revoked = True
    rid = start(client, aid)
    assert tool_spans(client.get(f"/runs/{rid}").json())[0]["output"]["error"] == (
        "conduit_auth_failed"
    )
    health = client.get("/settings/conduit").json()["health"]
    assert health["state"] == "failing" and health["error"]["code"] == "conduit_auth_failed"
    assert health["checked_at"] is not None
    # Fixed in Conduit: the next call that works clears it.
    fake.revoked = False
    start(client, aid)
    assert client.get("/settings/conduit").json()["health"]["state"] == "ok"


# ---------------------------------------------------------------- withdraw


def cancel(client, rid: str) -> None:
    (apr,) = client.get(f"/runs/{rid}").json()["approvals"]
    res = client.post(f"/runs/{rid}/approvals/{apr['id']}", json={"decision": "cancelled"})
    assert res.is_success, res.text


def approval(client, rid: str) -> dict[str, Any]:
    return client.get(f"/runs/{rid}").json()["approvals"][0]


def test_a_cancel_during_the_held_call_cancels_the_hold_and_withdraws_it(client, fake, api_db):
    """XDX-05/TPR-08: the cancel arrives while tools/call is with Conduit. The run was
    `running`, so the cancel only asked it to stop; the hold must not be left pending
    (and approvable in Conduit) behind it."""
    import psycopg

    aid = sample(client)

    def cancel_now() -> None:
        with psycopg.connect(api_db, autocommit=True) as conn:
            conn.execute(
                "UPDATE runs SET cancel_requested_at = now(), cancel_requested_by = 'usr_late'"
                " WHERE status = 'running'"
            )

    fake.on_hold = cancel_now
    rid = start(client, aid)
    run = client.get(f"/runs/{rid}").json()
    assert run["status"] == "cancelled" and run["error_code"] == "cancelled"
    (apr,) = run["approvals"]
    assert apr["decision"] == "cancelled" and apr["decided_by"] == "usr_late"
    assert apr["withdraw_state"] == "done"
    (withdrawn,) = fake.sent("withdraw_call")
    assert withdrawn["arguments"]["call_id"] == "call-1"
    assert fake.status["status"] == "withdrawn"
    assert all(s["status"] != "running" for s in run["spans"])
    # Nothing waits: no approval to show, nothing to poll, no job to run.
    assert client.get("/approvals").json()["total"] == 0
    assert poll(client) == 0
    assert drain(client) == 0
    assert sql(client, "SELECT status FROM jobs WHERE run_id = %s", rid) == [{"status": "done"}]


def test_withdraw_fails_honestly_when_conduit_had_already_approved(client, fake):
    _, rid = hold(client, fake)
    fake.status = {"status": "approved", "executed": True, "result": {"ok": True}}
    cancel(client, rid)
    apr = approval(client, rid)
    assert apr["decision"] == "cancelled" and apr["withdraw_state"] == "failed"
    assert "already approved" in apr["withdraw_error"]


def test_withdraw_is_retried_by_the_poller_until_conduit_answers(client, fake):
    _, rid = hold(client, fake)
    fake.fail_mcp = [503] * 8  # every attempt and its retries fail
    cancel(client, rid)
    apr = approval(client, rid)
    assert apr["withdraw_state"] == "pending" and apr["withdraw_error"]
    assert fake.status["status"] == "pending"
    fake.fail_mcp = []
    sql(client, "UPDATE approvals SET next_withdraw_at = now()")
    assert poll(client) == 1
    assert approval(client, rid)["withdraw_state"] == "done"
    assert fake.status["status"] == "withdrawn"


def test_withdraw_gives_up_after_its_retries(client, fake):
    _, rid = hold(client, fake)
    sql(client, "UPDATE conduit_connections SET url = 'http://127.0.0.1:9'")
    cancel(client, rid)
    for _ in range(len(holds.WITHDRAW_BACKOFF)):
        assert approval(client, rid)["withdraw_state"] == "pending"
        sql(client, "UPDATE approvals SET next_withdraw_at = now()")
        poll(client)
    apr = approval(client, rid)
    assert apr["withdraw_state"] == "failed" and "Gave up" in apr["withdraw_error"]


def test_an_older_conduit_without_withdraw_call_fails_the_withdrawal(client, fake):
    _, rid = hold(client, fake)
    fake.missing = {"withdraw_call"}
    cancel(client, rid)
    apr = approval(client, rid)
    assert (
        apr["withdraw_state"] == "failed" and "Reject the call in Conduit" in apr["withdraw_error"]
    )


def test_a_cancel_whose_withdraw_never_started_is_picked_up(client, fake):
    _, rid = hold(client, fake)
    # As if the server stopped right after committing the cancel.
    sql(
        client,
        "UPDATE approvals SET decision = 'cancelled', decided_by = 'u',"
        " decided_at = now() - interval '1 minute', next_poll_at = NULL WHERE run_id = %s",
        rid,
    )
    assert poll(client) == 1
    assert approval(client, rid)["withdraw_state"] == "done"


# ---------------------------------------------------------------- disconnect


def test_disconnect_names_what_it_touches_and_resolves_the_holds(client, fake):
    aid, rid = hold(client, fake)
    affected = client.get("/settings/conduit").json()["affected"]
    assert affected["held_runs"] == 1 and affected["agents"] == ["IT triage (Conduit)"]
    res = client.delete("/settings/conduit")
    assert res.status_code == 200 and res.json() == {"released_holds": 1}
    assert fake.status["status"] == "withdrawn"
    apr = approval(client, rid)
    assert apr["decision"] == "disconnected" and apr["withdraw_state"] == "done"
    assert drain(client) == 1
    run = client.get(f"/runs/{rid}").json()
    assert run["status"] == "succeeded"
    assert tool_spans(run)[-1]["output"]["error"] == "conduit_disconnected"
    assert client.get("/settings/conduit").json()["connected"] is False
    (event,) = sql(
        client,
        "SELECT e.detail FROM settings_events e JOIN runs r ON r.project_id = e.project_id"
        " WHERE e.action = 'conduit.delete' AND r.id = %s",
        rid,
    )
    assert event["detail"] == {"released_holds": 1}


# ---------------------------------------------------------------- fast resume


def test_refresh_polls_now_and_resumes_an_approved_run(client, fake):
    _, rid = hold(client, fake)
    fake.status = {"status": "approved", "executed": True, "result": {"status": "reset_link_sent"}}
    res = client.post(f"/runs/{rid}/conduit/refresh", json={"poll": True})
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["held"] and out["polled"] and out["decision"] == "approved"
    assert out["run_status"] == "queued"
    assert drain(client) == 1
    assert client.get(f"/runs/{rid}").json()["status"] == "succeeded"
    # Nothing held any more: nothing to do.
    assert client.post(f"/runs/{rid}/conduit/refresh").json()["held"] is False


def test_refresh_is_rate_limited_and_a_heartbeat_caps_the_backoff(client, fake, caller):
    _, rid = hold(client, fake)
    first = client.post(f"/runs/{rid}/conduit/refresh").json()
    assert first["polled"] and first["decision"] == "pending"
    again = client.post(f"/runs/{rid}/conduit/refresh").json()
    assert not again["polled"]  # at most every 2 s per hold
    # A 60 s backoff shrinks to 15 s while someone watches.
    sql(
        client,
        "UPDATE approvals SET poll_interval_s = 60,"
        " next_poll_at = now() + interval '60 seconds' WHERE run_id = %s",
        rid,
    )
    assert client.post(f"/runs/{rid}/conduit/refresh", json={"poll": False}).json()["held"]
    (row,) = sql(
        client,
        "SELECT extract(epoch FROM next_poll_at - now()) AS wait,"
        " watched_until > now() AS watched FROM approvals WHERE run_id = %s",
        rid,
    )
    assert row["watched"] and row["wait"] <= 15
    assert poll(client) == 1
    (row,) = sql(client, "SELECT poll_interval_s FROM approvals WHERE run_id = %s", rid)
    assert row["poll_interval_s"] == 15
    caller.act_as(project="prj_other")
    assert client.post(f"/runs/{rid}/conduit/refresh").status_code == 404


def test_polling_is_bounded_and_times_out_a_blackholed_conduit(client, fake, monkeypatch):
    """Twelve holds, a Conduit that never answers: at most five polls at once, each
    abandoned after the per-call timeout, and every hold rescheduled."""
    _, rid = hold(client, fake)
    held = [rid]
    for n in range(11):
        copy = f"run_{n:012x}"
        sql(
            client,
            "INSERT INTO runs (id, project_id, agent_id, version_id, input, created_by, status)"
            " SELECT %s, project_id, agent_id, version_id, input, created_by, 'waiting_approval'"
            " FROM runs WHERE id = %s",
            copy,
            rid,
        )
        sql(
            client,
            "INSERT INTO approvals (id, run_id, step, call_index, tool, args, expires_at,"
            " source, external_call_id, next_poll_at, poll_interval_s)"
            " VALUES (%s, %s, 1, 0, 'conduit__reset_password', '{}',"
            " now() + interval '1 hour', 'conduit', %s, now(), 5)",
            f"apr_{n:012x}",
            copy,
            f"call-x{n}",
        )
        held.append(copy)
    in_flight = 0
    peak = 0

    async def blackhole(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        if request.url.path == "/oauth/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 600})
        in_flight += 1
        peak = max(peak, in_flight)
        try:
            await asyncio.sleep(30)
        finally:
            in_flight -= 1
        raise AssertionError("unreachable")

    hub = client.app.state.models.conduit
    hub.client = ConduitClient(httpx.AsyncClient(transport=httpx.MockTransport(blackhole)))
    monkeypatch.setattr(holds, "CALL_TIMEOUT_SECONDS", 0.2)
    sql(client, "UPDATE approvals SET next_poll_at = now() WHERE run_id = ANY(%s)", held)
    began = time.monotonic()
    assert client.portal.call(holds.poll_due, client.app.state.pool, hub) == 12
    took = time.monotonic() - began
    assert peak == holds.POLL_CONCURRENCY
    assert took < 2.0  # three waves of 0.2 s, not twelve 30 s calls
    rows = sql(
        client, "SELECT decision, poll_interval_s FROM approvals WHERE run_id = ANY(%s)", held
    )
    assert len(rows) == 12
    assert all(r["decision"] == "pending" and r["poll_interval_s"] == 10 for r in rows)


# ---------------------------------------------------------------- retries by risk


def test_a_low_risk_call_rides_out_a_gateway_hiccup(client, fake):
    fake.hits = []
    aid = sample(client)
    fake.fail_mcp = [503, 502]
    rid = start(client, aid)
    (span,) = tool_spans(client.get(f"/runs/{rid}").json())
    assert span["status"] == "ok" and "conduit_transient" not in span["attrs"]
    assert len(fake.sent("search_documents")) == 1


def test_a_high_risk_call_is_not_resent_and_its_run_cant_become_a_case(client, fake):
    aid = sample(client)
    real = fake.mcp

    def fail_reset(request):
        msg = request.get_json()
        if msg["method"] == "tools/call" and msg["params"]["name"] == "reset_password":
            fake.calls.append({**msg["params"], "failed": True})
            from werkzeug import Response

            return Response("bad gateway", 502)
        return real(request)

    fake.server.clear()
    fake.server.expect_request("/oauth/token", method="POST").respond_with_handler(fake.token)
    fake.server.expect_request("/mcp", method="POST").respond_with_handler(fail_reset)
    rid = start(client, aid, TICKET)
    run = client.get(f"/runs/{rid}").json()
    reset = [s for s in tool_spans(run) if s["name"] == "tool.conduit__reset_password"]
    assert reset and reset[0]["attrs"]["conduit_transient"] is True
    assert reset[0]["output"]["error"] == "conduit_unreachable"
    sent = [c for c in fake.calls if c["name"] == "reset_password"]
    assert len(sent) == 1  # sent once, never again
    res = client.post(
        f"/agents/{aid}/cases", json={"run_id": rid, "expected_category": run["output"]["category"]}
    )
    assert res.status_code == 409 and "temporary error" in res.json()["detail"]


def test_risk_comes_from_conduits_meta(client, fake):
    fake.risk_meta = {"search_documents": "high"}
    tools = {t["name"]: t["risk"] for t in client.post("/settings/conduit/test").json()["tools"]}
    assert tools["conduit.search_documents"] == "high"


# ---------------------------------------------------------------- per-agent identity


def test_an_agent_can_have_its_own_conduit_agent(client, fake, caller):
    aid = sample(client)
    view = client.get(f"/agents/{aid}/conduit").json()
    assert view["effective"] == "workspace" and view["uses_conduit"]
    assert view["own"] == {"connected": False}

    res = client.put(f"/agents/{aid}/conduit", json=settings_body(fake, client_id="agent-2"))
    assert res.status_code == 200, res.text
    assert res.json()["agent_id"] == aid and res.json()["client_id"] == "agent-2"
    view = client.get(f"/agents/{aid}/conduit").json()
    assert view["effective"] == "agent" and view["own"]["client_id"] == "agent-2"
    assert view["workspace"]["client_id"] == "agent-1"
    assert client.get(f"/tools?agent_id={aid}").json()["conduit"]["identity"] == "agent"

    fake.hits = []
    rid = start(client, aid)
    # The run called Conduit as the agent's own identity.
    assert [c["_client"] for c in fake.sent("search_documents")] == ["agent-2"]
    assert client.get(f"/runs/{rid}").json()["status"] == "succeeded"
    # The workspace connection is untouched and still used by other agents.
    assert client.get("/settings/conduit").json()["client_id"] == "agent-1"

    caller.act_as(project=caller.principal.workspace, role="member")
    assert client.put(f"/agents/{aid}/conduit", json=settings_body(fake)).status_code == 403
    assert client.delete(f"/agents/{aid}/conduit").status_code == 403
    caller.act_as(project=caller.principal.workspace, role="owner")
    assert client.delete(f"/agents/{aid}/conduit").json() == {"released_holds": 0}
    assert client.get(f"/agents/{aid}/conduit").json()["effective"] == "workspace"


def test_holds_made_by_an_agents_identity_are_polled_and_released_with_it(client, fake):
    aid = sample(client)
    assert client.put(
        f"/agents/{aid}/conduit", json=settings_body(fake, client_id="agent-2")
    ).is_success
    rid = start(client, aid)
    assert client.get(f"/runs/{rid}").json()["status"] == "waiting_approval"
    fake.client_ids.clear()
    assert client.get(f"/agents/{aid}/conduit").json()["own"]["held_runs"] == 1
    assert client.get("/settings/conduit").json()["affected"]["held_runs"] == 0
    res = client.delete(f"/agents/{aid}/conduit")
    assert res.json() == {"released_holds": 1}
    assert approval(client, rid)["decision"] == "disconnected"


# ---------------------------------------------------------------- spec hash and drift


def test_conduit_specs_are_part_of_a_versions_identity(client, fake):
    aid = sample(client)
    (v1,) = sql(
        client, "SELECT id, content_hash, tool_specs FROM agent_versions WHERE agent_id = %s", aid
    )
    body = {
        "system_prompt": "Search the documents.\nReply with only a JSON object",
        "model": "fake:triage",
        "tools": ["conduit.search_documents"],
    }
    first = client.post(f"/agents/{aid}/versions", json=body)
    assert first.status_code == 201
    assert client.post(f"/agents/{aid}/versions", json=body).status_code == 409  # identical
    # Conduit changed the tool's schema: the same fields are a different version now.
    TOOLS_BEFORE = list(__import__("tests.test_conduit", fromlist=["TOOLS"]).TOOLS)
    import tests.test_conduit as tc

    tc.TOOLS[0] = (
        "search_documents",
        True,
        {"query": {"type": "string"}, "k": {"type": "integer"}},
    )
    try:
        second = client.post(f"/agents/{aid}/versions", json=body)
        assert second.status_code == 201, second.text
        assert second.json()["content_hash"] != first.json()["content_hash"]
    finally:
        tc.TOOLS[:] = TOOLS_BEFORE


def test_versions_saved_before_spec_hashing_are_still_recognised(client, fake):
    """A version whose hash predates W9 (no specs in it) is identical to a resubmission
    with the same specs, and not to one whose specs changed."""
    from app.agents import VersionFields, content_hash

    aid = sample(client)
    body = {
        "system_prompt": "Old prompt.\nReply with only a JSON object",
        "model": "fake:triage",
        "tools": ["conduit.search_documents"],
    }
    made = client.post(f"/agents/{aid}/versions", json=body).json()
    legacy = content_hash(VersionFields(**body))
    assert made["content_hash"] != legacy
    sql(client, "UPDATE agent_versions SET content_hash = %s WHERE id = %s", legacy, made["id"])
    res = client.post(f"/agents/{aid}/versions", json=body)
    assert res.status_code == 409 and f"v{made['number']}" in res.json()["detail"]


def test_the_eval_cache_key_includes_the_specs():
    case = {"id": "case_1", "input": {}, "expected": {}, "recorded_tools": {}}
    plain = cache_key(case, "h", 1, 100, "fake:triage")
    assert plain == cache_key(case, "h", 1, 100, "fake:triage", None)  # unchanged without
    assert cache_key(case, "h", 1, 100, "fake:triage", "s1") != plain
    assert cache_key(case, "h", 1, 100, "fake:triage", "s1") != cache_key(
        case, "h", 1, 100, "fake:triage", "s2"
    )


def test_drift_shows_changed_tools_and_refresh_makes_a_new_version(client, fake):
    import tests.test_conduit as tc

    aid = sample(client)
    drift = client.get(f"/agents/{aid}/conduit/drift").json()
    assert drift["changed"] is False and drift["live_version"] == 1
    assert client.post(f"/agents/{aid}/conduit/refresh-specs").status_code == 409

    before = list(tc.TOOLS)
    tc.TOOLS[1] = (
        "reset_password",
        False,
        {"email": {"type": "string"}, "reason": {"type": "string"}, "ticket": {"type": "string"}},
    )
    try:
        drift = client.get(f"/agents/{aid}/conduit/drift").json()
        assert drift["changed"] and drift["refreshable"]
        changed = {t["name"]: t for t in drift["tools"]}
        assert changed["conduit.reset_password"] == {
            "name": "conduit.reset_password",
            "change": "changed",
            "fields": ["parameters"],
        }
        assert changed["conduit.search_documents"]["change"] == "same"
        res = client.post(f"/agents/{aid}/conduit/refresh-specs")
        assert res.status_code == 201, res.text
        assert res.json()["version"]["number"] == 2 and res.json()["refreshed_from"] == 1
        (v1,) = sql(client, "SELECT id FROM agent_versions WHERE number = 1 AND agent_id = %s", aid)
        (base,) = sql(
            client,
            "SELECT base_version_id FROM agent_versions WHERE number = 2 AND agent_id = %s",
            aid,
        )
        assert base["base_version_id"] == v1["id"]
        (v2,) = sql(
            client, "SELECT tool_specs FROM agent_versions WHERE number = 2 AND agent_id = %s", aid
        )
        assert "ticket" in v2["tool_specs"]["conduit.reset_password"]["parameters"]["properties"]
        # Not live until it is evaluated and promoted.
        assert client.get(f"/agents/{aid}").json()["live_version"] == 1
        res = client.post(f"/agents/{aid}/conduit/refresh-specs")
        assert res.status_code == 409 and res.json()["code"] == "version_exists"
        fake.missing = {"reset_password"}
        drift = client.get(f"/agents/{aid}/conduit/drift").json()
        assert not drift["refreshable"]
    finally:
        tc.TOOLS[:] = before


def test_refresh_keeps_the_live_versions_output_contract(client, fake):
    """A JSON agent's refreshed version is still a JSON agent: same contract, a hash
    that includes it, based on the live version."""
    import tests.test_conduit as tc
    from app.agents import OutputSchema, VersionFields, content_hash

    aid = sample(client)
    contract = {
        "preset": "json",
        "schema": {"type": "object", "properties": {"due": {"type": "string"}}},
    }
    (live,) = sql(
        client,
        "UPDATE agent_versions SET output_schema = %s WHERE agent_id = %s"
        " RETURNING id, system_prompt, model, tools, max_steps",
        Jsonb(contract),
        aid,
    )
    before = list(tc.TOOLS)
    props = {"query": {"type": "string"}, "k": {"type": "integer"}}
    tc.TOOLS[0] = ("search_documents", True, props)
    try:
        res = client.post(f"/agents/{aid}/conduit/refresh-specs")
        assert res.status_code == 201, res.text
        version = res.json()["version"]
        assert version["output_schema"] == contract
        (v2,) = sql(
            client,
            "SELECT output_schema, base_version_id, content_hash, tool_specs FROM agent_versions"
            " WHERE id = %s",
            version["id"],
        )
        assert v2["output_schema"] == contract and v2["base_version_id"] == live["id"]
        fields = VersionFields(
            system_prompt=live["system_prompt"],
            model=live["model"],
            tools=live["tools"],
            max_steps=live["max_steps"],
            output_schema=OutputSchema.model_validate(contract),
        )
        assert v2["content_hash"] == content_hash(fields, tool_specs=v2["tool_specs"])
    finally:
        tc.TOOLS[:] = before


# ---------------------------------------------------------------- the sample


def test_the_sample_needs_its_grants_and_offers_a_search_only_variant(client, fake):
    fake.missing = {"reset_password"}
    res = client.post("/agents/sample/conduit")
    assert res.status_code == 409 and res.json()["code"] == "conduit_not_granted"
    assert res.json()["missing"] == ["conduit.reset_password"]
    assert res.json()["grants_url"] == "http://localhost:3001/app/grants"
    res = client.post("/agents/sample/conduit?variant=search")
    assert res.status_code == 201, res.text
    (version,) = sql(
        client, "SELECT tools FROM agent_versions WHERE agent_id = %s", res.json()["id"]
    )
    assert version["tools"] == ["conduit.search_documents"]


def test_the_sample_check_finds_the_planted_invoice(client, fake):
    fake.hits = [{"chunk_id": "c_9", "title": "Vendor invoice INV-5512", "text": "due"}]
    assert client.get("/settings/conduit/sample-check").json()["ready"] is True
    (search,) = fake.sent("search_documents")
    assert search["arguments"] == {"query": "INV-5512"}
    fake.hits = []
    out = client.get("/settings/conduit/sample-check").json()
    assert out["ready"] is False and out["reason"] == "sample_missing"
    assert out["documents_url"] == "http://localhost:3001/app/documents"
    fake.refuse["search_documents"] = "DENIED"
    assert client.get("/settings/conduit/sample-check").json()["reason"] == "search_refused"
