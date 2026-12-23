"""Webhooks (TPR-19): admin-only endpoints, events written with the change, signed
delivery from the outbox with retries, and "Send test"."""

import hashlib
import hmac
import json
import os
from collections.abc import Iterator

import pytest
from werkzeug import Request, Response

from app import notify
from app.config import get_settings
from app.keys import KeyStore, SecretBox
from app.notify import Notifier, sign
from app.runtime.fake_model import FakeModelClient
from tests.conftest import drain
from tests.test_approvals import hold
from tests.test_durability import Model, sql, start, use
from tests.test_release_api import BETTER_PROMPT, eval_of, new_version, setup
from tests.test_runs_api import text_turn


@pytest.fixture
def hooks(client, monkeypatch) -> Iterator[Notifier]:
    monkeypatch.setattr(get_settings(), "webhook_url_allow_private", True)
    # Deliveries are global; earlier tests' rows (sealed with other keys) aren't ours.
    sql(client, "DELETE FROM notification_outbox")
    box = SecretBox(os.urandom(32))
    client.app.state.keys = KeyStore(box)
    notifier = Notifier(box)
    client.app.state.notifier = notifier
    yield notifier
    client.portal.call(notifier.aclose)


def deliver(client, notifier: Notifier) -> int:
    return client.portal.call(notifier.deliver_due, client.app.state.pool)


def create(client, httpserver, events=("eval.finished", "run.failed", "approval.requested")):
    res = client.post(
        "/settings/webhooks",
        json={"url": httpserver.url_for("/hook"), "events": list(events), "description": "CI"},
    )
    assert res.status_code == 201, res.text
    return res.json()


def verify(secret: str, request: Request) -> dict:
    header = request.headers["X-Tracebase-Signature"]
    parts = dict(p.split("=", 1) for p in header.split(","))
    body = request.get_data()
    expected = hmac.new(secret.encode(), f"{parts['t']}.".encode() + body, hashlib.sha256)
    assert hmac.compare_digest(parts["v1"], expected.hexdigest())
    return json.loads(body)


def test_endpoints_are_admin_only_and_the_secret_is_shown_once(client, caller, hooks, httpserver):
    made = create(client, httpserver)
    assert made["secret"].startswith("whsec_") and made["secret_last4"] == made["secret"][-4:]
    listed = client.get("/settings/webhooks").json()
    assert listed["enabled"] and listed["events"] == list(notify.EVENTS)
    (endpoint,) = listed["endpoints"]
    assert "secret" not in endpoint and "sealed_secret" not in endpoint
    assert endpoint["events"] == ["approval.requested", "eval.finished", "run.failed"]
    project = caller.principal.workspace
    caller.act_as(project=project, role="member")
    assert client.get("/settings/webhooks").status_code == 403
    assert client.post(
        "/settings/webhooks", json={"url": "https://x.test", "events": []}
    ).status_code in (403, 422)
    caller.act_as(project=project, role="admin")
    actions = [e["action"] for e in client.get("/settings/events").json()["events"]]
    assert actions == ["webhook.create"]


def test_update_rotate_and_delete_are_audited(client, hooks, httpserver):
    made = create(client, httpserver)
    url = f"/settings/webhooks/{made['id']}"
    updated = client.put(url, json={"url": made["url"], "events": ["run.failed"], "enabled": False})
    assert updated.status_code == 200 and updated.json()["events"] == ["run.failed"]
    assert not updated.json()["enabled"]
    rotated = client.post(f"{url}/rotate").json()
    assert rotated["secret"] != made["secret"]
    assert client.delete(url).status_code == 204
    assert client.get(url + "/deliveries").status_code == 404
    events = client.get("/settings/events").json()["events"]
    assert [e["action"] for e in events] == [
        "webhook.delete",
        "webhook.rotate",
        "webhook.update",
        "webhook.create",
    ]
    assert events[2]["detail"] == {"events": ["run.failed"], "enabled": False}
    assert all("whsec_" not in json.dumps(e) for e in events)


def test_bad_urls_and_unknown_events_are_refused(client, hooks, monkeypatch):
    bad = client.post("/settings/webhooks", json={"url": "https://x.test", "events": ["run.won"]})
    assert bad.status_code == 422
    monkeypatch.setattr(get_settings(), "webhook_url_allow_private", False)
    local = client.post(
        "/settings/webhooks", json={"url": "https://127.0.0.1/hook", "events": ["run.failed"]}
    )
    assert local.status_code == 422 and local.json()["code"] == "invalid_url"
    plain = client.post(
        "/settings/webhooks", json={"url": "http://example.com/hook", "events": ["run.failed"]}
    )
    assert plain.status_code == 422 and "https" in plain.json()["detail"]


def test_without_a_secrets_key_webhooks_are_off(client):
    assert client.get("/settings/webhooks").json()["enabled"] is False
    res = client.post(
        "/settings/webhooks", json={"url": "https://x.test", "events": ["run.failed"]}
    )
    assert res.status_code == 503 and res.json()["code"] == "webhooks_disabled"


def test_an_eval_verdict_is_delivered_signed(client, hooks, httpserver):
    made = create(client, httpserver, events=["eval.finished"])
    received = []

    def handler(request: Request) -> Response:
        received.append((request.headers, verify(made["secret"], request)))
        return Response("ok")

    httpserver.expect_request("/hook", method="POST").respond_with_handler(handler)
    aid = setup(client)["id"]
    ev = eval_of(client, aid, new_version(client, aid, BETTER_PROMPT)["id"])
    assert deliver(client, hooks) == 1
    ((headers, body),) = received
    assert headers["X-Tracebase-Event"] == "eval.finished"
    assert headers["X-Tracebase-Delivery"] == body["id"]
    assert body["type"] == "eval.finished" and body["data"]["eval_id"] == ev["id"]
    assert body["data"]["verdict"] == "pass" and body["data"]["status"] == "done"
    assert body["data"]["url"].endswith(f"/app/evals/{ev['id']}")
    assert deliver(client, hooks) == 0  # delivered once
    (row,) = client.get(f"/settings/webhooks/{made['id']}/deliveries").json()["deliveries"]
    assert row["status"] == "delivered" and row["attempts"] == 1


def test_failed_runs_and_approval_requests_are_events(client, hooks, httpserver):
    create(client, httpserver, events=["run.failed", "approval.requested"])
    use(client, Model(text_turn("not json")))
    rid = start(client, make_failing_agent(client))
    drain(client)
    use(client, FakeModelClient())
    hold(client)
    rows = sql(client, "SELECT event, payload FROM notification_outbox ORDER BY id")
    events = [r["event"] for r in rows if r["payload"].get("run_id")]
    assert events[-2:] == ["run.failed", "approval.requested"]
    failed = next(r["payload"] for r in rows if r["event"] == "run.failed")
    assert failed["run_id"] == rid and failed["error_code"] == "invalid_output"
    requested = rows[-1]["payload"]
    assert requested["tool"] == "reset_password" and requested["source"] == "tracebase"


def test_failures_back_off_then_give_up(client, hooks, httpserver, monkeypatch):
    monkeypatch.setattr(get_settings(), "webhook_max_attempts", 2)
    made = create(client, httpserver, events=["run.failed"])
    httpserver.expect_request("/hook").respond_with_data("down", status=503)
    use(client, Model(text_turn("not json")))
    rid = start(client, make_failing_agent(client))
    drain(client)
    assert deliver(client, hooks) == 1
    (row,) = sql(
        client,
        "SELECT status, attempts, last_status, extract(epoch FROM next_attempt_at - now()) AS wait"
        " FROM notification_outbox WHERE endpoint_id = %s",
        made["id"],
    )
    assert row["status"] == "pending" and row["attempts"] == 1 and row["last_status"] == 503
    assert 5 < row["wait"] <= 10
    assert deliver(client, hooks) == 0  # not due yet
    sql(client, "UPDATE notification_outbox SET next_attempt_at = now()")
    assert deliver(client, hooks) == 1
    (row,) = sql(
        client,
        "SELECT status, attempts FROM notification_outbox WHERE endpoint_id = %s",
        made["id"],
    )
    assert row == {"status": "failed", "attempts": 2}
    endpoint = client.get("/settings/webhooks").json()["endpoints"][0]
    assert endpoint["last_status"] == 503 and "503" in endpoint["last_error"]
    assert rid


def make_failing_agent(client) -> str:
    res = client.post(
        "/agents", json={"name": "F", "slug": "f", "system_prompt": "p", "model": "fake-triage"}
    )
    return res.json()["id"]


def test_send_test_reports_the_endpoints_answer(client, hooks, httpserver):
    made = create(client, httpserver)
    httpserver.expect_request("/hook").respond_with_data("nope", status=401)
    res = client.post(f"/settings/webhooks/{made['id']}/test").json()
    assert res == {"ok": False, "status": 401, "error": "The endpoint answered 401."}
    httpserver.clear()
    seen = []

    def handler(request: Request) -> Response:
        seen.append(verify(made["secret"], request))
        return Response("ok")

    httpserver.expect_request("/hook").respond_with_handler(handler)
    assert client.post(f"/settings/webhooks/{made['id']}/test").json()["ok"] is True
    assert seen[0]["type"] == "webhook.test"
    assert not sql(client, "SELECT 1 FROM notification_outbox WHERE endpoint_id = %s", made["id"])


def test_disabled_endpoints_get_nothing(client, hooks, httpserver):
    made = create(client, httpserver, events=["run.failed"])
    client.put(
        f"/settings/webhooks/{made['id']}",
        json={"url": made["url"], "events": ["run.failed"], "enabled": False},
    )
    use(client, Model(text_turn("not json")))
    start(client, make_failing_agent(client))
    drain(client)
    assert not sql(client, "SELECT 1 FROM notification_outbox WHERE endpoint_id = %s", made["id"])


def test_signatures_match_the_documented_scheme():
    body = b'{"a":1}'
    expected = hmac.new(b"whsec_x", b"1700000000." + body, hashlib.sha256).hexdigest()
    assert sign("whsec_x", 1700000000, body) == f"t=1700000000,v1={expected}"
