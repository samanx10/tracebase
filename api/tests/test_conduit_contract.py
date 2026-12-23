"""Tracebase against what Conduit really sends: a stand-in gateway that answers with
Conduit's own contract fixtures (contract K3).

The files in tests/contracts/conduit-mcp are copies of conduit/contracts/mcp, which
Conduit's gateway test writes by driving a real gateway (token, tools/list, allowed,
refused and held calls, get_call_status in every state, withdraw_call, a bad token).
scripts/sync-conduit-contracts.sh copies them; its --check mode is the drift check
in the joint workflow. So a change to Conduit's wire format either fails Conduit's
own test or, once the fixtures are regenerated, this one.

Two directions are checked: Tracebase reads every response correctly, and what
Tracebase sends has the shape of the fixture's request (the same JSON-RPC envelope,
argument names and _meta keys).
"""

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pytest_httpserver import HTTPServer
from werkzeug import Request, Response

from app.conduit import ConduitClient, ConduitHub
from app.conduit.client import CallMeta, ConduitUnavailable, Connection
from app.config import get_settings
from app.keys import SecretBox
from tests.conftest import drain
from tests.test_conduit import (
    INVOICE,
    TICKET,
    isolated_holds,  # noqa: F401  (autouse: holds of other tests aren't polled here)
    poll,
    sample,
    start,
)
from tests.test_durability import sql

FIXTURES = Path(__file__).parent / "contracts" / "conduit-mcp"
SECRET = "contract-secret-1234"


def fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def manifest() -> dict[str, Any]:
    return fixture("manifest")


# Which fixture answers which tool. reset_password is the high-risk tool the
# fixtures' agent was granted; lookup_user one it wasn't.
BY_TOOL = {
    "search_documents": "call_ok",
    "lookup_user": "call_refused",
    "reset_password": "call_held",
}
HELD_CALL_ID = fixture("call_held")["response"]["body"]["result"]["structuredContent"]["call_id"]


class ContractConduit:
    """Answers only with fixture responses, and keeps what Tracebase sent."""

    def __init__(self, server: HTTPServer):
        self.server = server
        # The fixture get_call_status answers with (status_pending, status_approved, ...).
        self.status = "status_pending"
        # Every token is refused, as for a revoked agent.
        self.refuse_tokens = False
        # Text in place of the fixture's search hit, so the sample agent meets the
        # planted invoice; the hit's shape stays the fixture's.
        self.search_text: str | None = None
        self.sent: list[tuple[str, dict[str, Any]]] = []
        server.expect_request("/oauth/token", method="POST").respond_with_handler(self.token)
        server.expect_request("/mcp", method="POST").respond_with_handler(self.mcp)

    @property
    def url(self) -> str:
        return self.server.url_for("").rstrip("/")

    def reply(self, name: str, request_id: Any = None) -> Response:
        response = fixture(name)["response"]
        body = response["body"]
        if isinstance(body, dict) and request_id is not None and "jsonrpc" in body:
            body = {**body, "id": request_id}
        result = body.get("result") if isinstance(body, dict) else None
        payload = result.get("structuredContent") if isinstance(result, dict) else None
        if isinstance(result, dict) and isinstance(payload, dict):
            # The fixtures' times are one fixed placeholder; a hold must not have
            # expired before the test starts.
            if payload.get("expires_at"):
                payload["expires_at"] = (datetime.now(UTC) + timedelta(days=1)).isoformat()
            if name == "call_ok" and self.search_text is not None:
                payload["hits"][0]["text"] = self.search_text
            result["content"][0]["text"] = json.dumps(payload)
        return Response(
            json.dumps(body),
            response["status"],
            headers=response.get("headers") or {},
            content_type="application/json",
        )

    def token(self, request: Request) -> Response:
        self.sent.append(("token", {"form": dict(request.form)}))
        if self.refuse_tokens or request.form.get("client_secret") != SECRET:
            return Response('{"error":"invalid_client"}', 401, content_type="application/json")
        return self.reply("token")

    def mcp(self, request: Request) -> Response:
        if request.headers.get("Authorization") != "Bearer <access_token>":
            return self.reply("unauthorized")
        message = request.get_json()
        if message["method"] == "tools/list":
            name = "tools_list"
        else:
            tool = message["params"]["name"]
            if tool == "get_call_status":
                name = self.status
            elif tool == "withdraw_call":
                name = "withdraw"
            else:
                name = BY_TOOL.get(tool, "call_refused")
        self.sent.append((name, message))
        return self.reply(name, message.get("id"))

    def requests(self, name: str) -> list[dict[str, Any]]:
        return [body for sent, body in self.sent if sent == name]


def assert_shaped_like(name: str, sent: dict[str, Any]) -> None:
    """What Tracebase sent has the fixture request's envelope, arguments and _meta keys."""
    want = fixture(name)["request"]["json"]
    assert set(sent) == set(want), (name, sent)
    assert sent["jsonrpc"] == "2.0" and sent["method"] == want["method"]
    if want["method"] != "tools/call":
        return
    params, want_params = sent["params"], want["params"]
    assert set(params) == set(want_params), (name, params)
    assert params["name"] == want_params["name"]
    assert set(params["arguments"]) == set(want_params["arguments"]), (name, params)
    meta = params["_meta"]
    assert meta.get("trace_id"), name
    # Never a key Conduit doesn't know; system tools send only the trace id.
    assert set(meta) <= set(want_params["_meta"]), (name, meta)
    if "caller" in meta:
        assert set(meta["caller"]) == set(want_params["_meta"]["caller"])


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture(name="stand_in")
def contract_conduit(httpserver: HTTPServer) -> ContractConduit:
    return ContractConduit(httpserver)


def connection(stand_in: ContractConduit) -> Connection:
    return Connection(
        project="prj_contract",
        url=stand_in.url,
        client_id="agent-contract",
        client_secret=SECRET,
        web_url=None,
        version="v1",
    )


# ---------------------------------------------------------------- the files


def test_the_fixtures_are_complete():
    m = manifest()
    assert {"withdraw_call", "conduit/risk"} <= set(m["requires"])
    on_disk = {p.stem for p in FIXTURES.glob("*.json")} - {"manifest"}
    assert on_disk == set(m["scenarios"])
    for name in m["scenarios"]:
        x = fixture(name)
        assert x["about"] and x["request"]["path"] in ("/mcp", "/oauth/token")
        assert isinstance(x["response"]["status"], int)


# ---------------------------------------------------------------- the client


def test_the_client_reads_every_response(stand_in):
    conn = connection(stand_in)

    async def story() -> None:
        client = ConduitClient(allow_private=True)
        try:
            tools = {t["name"]: t for t in await client.list_tools(conn)}
            assert {
                "search_documents",
                "reset_password",
                "get_call_status",
                "withdraw_call",
            } <= set(tools)
            assert tools["search_documents"]["risk"] == "low"
            assert tools["reset_password"]["risk"] == "high"
            assert tools["reset_password"]["approval"] == "required"
            assert tools["get_call_status"]["approval"] == "none"

            meta = CallMeta(
                trace_id="run_0123456789ab",
                trace_url="http://localhost:3002/app/runs/run_0123456789ab",
                caller={"product": "tracebase", "agent": "it-triage-conduit", "version": "v1"},
                idempotency_key="run_0123456789ab:1:0",
            )
            ok = await client.call(
                conn, "search_documents", {"query": "refund"}, meta=meta, risk="low"
            )
            assert ok.ok and ok.result["hits"][0]["chunk_id"] == "c_1"
            assert ok.decision == "ALLOWED" and ok.audit_id == 1

            refused = await client.call(conn, "lookup_user", {"email": "a@b.c"}, meta=meta)
            assert not refused.ok and refused.hold is None
            assert refused.result["error"] == "DENIED" and refused.audit_id == 2
            assert refused.result["source"] == "conduit"

            held = await client.call(
                conn, "reset_password", {"email": "a@b.c", "reason": "locked out"}, meta=meta
            )
            assert held.hold is not None and held.hold.call_id == HELD_CALL_ID
            assert held.hold.expires_at is not None and held.hold.audit_id == 3

            for status, word, executed in [
                ("status_pending", "pending", False),
                ("status_approved", "approved", True),
                ("status_rejected", "rejected", False),
                ("status_withdrawn", "withdrawn", False),
            ]:
                stand_in.status = status
                view = await client.call_status(conn, HELD_CALL_ID, trace_id="run_0123456789ab")
                assert view["status"] == word and view["executed"] is executed
                assert view["final"] is (word != "pending")

            stand_in.status = "status_unknown"
            with pytest.raises(ConduitUnavailable) as unknown:
                await client.call_status(conn, HELD_CALL_ID, trace_id="run_0123456789ab")
            assert unknown.value.code == "conduit_status_not_found"

            withdrawn = await client.withdraw(
                conn, HELD_CALL_ID, reason="run cancelled", trace_id="run_0123456789ab"
            )
            assert withdrawn["status"] == "withdrawn" and withdrawn["final"] is True
        finally:
            await client.aclose()

    run(story())
    # One token for the whole story, sent with the fixture's form fields.
    (token,) = stand_in.requests("token")
    assert set(token["form"]) == set(fixture("token")["request"]["form"])
    for name, body in stand_in.sent:
        if name != "token":
            assert_shaped_like(name, body)


def test_a_token_conduit_does_not_accept_is_an_auth_failure(stand_in):
    conn = connection(stand_in)

    async def story() -> str:
        client = ConduitClient(allow_private=True)
        try:
            await client.list_tools(conn)
            stand_in.refuse_tokens = True
            # Conduit stops accepting the cached token (the fixture's 401): one refresh, refused.
            client._tokens.clear()
            with pytest.raises(ConduitUnavailable) as exc:
                await client.list_tools(conn)
            return exc.value.code
        finally:
            await client.aclose()

    assert run(story()) == "conduit_auth_failed"


# ---------------------------------------------------------------- end to end


@pytest.fixture(name="linked")
def linked_conduit(client, stand_in: ContractConduit, monkeypatch) -> ContractConduit:
    monkeypatch.setattr(get_settings(), "conduit_url_allow_private", True)
    client.app.state.models.conduit = ConduitHub(SecretBox(os.urandom(32)), ConduitClient())
    stand_in.search_text = INVOICE
    res = client.put(
        "/settings/conduit",
        json={
            "url": stand_in.url,
            "web_url": "http://localhost:3001",
            "client_id": "agent-contract",
            "client_secret": SECRET,
        },
    )
    assert res.status_code == 200, res.text
    names = {t["name"] for t in res.json()["tools"]}
    assert names >= {"conduit.search_documents", "conduit.reset_password"}
    return stand_in


def held_run(client) -> str:
    rid = start(client, sample(client), TICKET)
    run = client.get(f"/runs/{rid}").json()
    assert run["status"] == "waiting_approval", run
    (apr,) = run["approvals"]
    assert apr["source"] == "conduit" and apr["call_id"] == HELD_CALL_ID
    return rid


@pytest.mark.parametrize(
    ("status", "decision", "summary"),
    [
        ("status_approved", "approved", "after approval in Conduit"),
        ("status_rejected", "rejected", "rejected in Conduit"),
        ("status_withdrawn", "withdrawn", "rejected in Conduit"),
    ],
)
def test_a_run_resumes_on_each_fixture_decision(client, linked, status, decision, summary):
    rid = held_run(client)
    assert poll(client) == 1
    assert client.get(f"/runs/{rid}").json()["status"] == "waiting_approval"

    linked.status = status
    assert poll(client) == 1
    assert drain(client) == 1
    run = client.get(f"/runs/{rid}").json()
    assert run["status"] == "succeeded", run
    assert summary in run["output"]["summary"]
    assert run["approvals"][0]["decision"] == decision
    for name, body in linked.sent:
        if name != "token":
            assert_shaped_like(name, body)
    (held,) = linked.requests("call_held")
    meta = held["params"]["_meta"]
    assert meta["trace_id"] == rid and meta["trace_url"].endswith(f"/app/runs/{rid}")
    assert meta["caller"]["product"] == "tracebase" and meta["idempotency_key"].startswith(rid)


def test_cancelling_withdraws_with_the_fixture_answer(client, linked):
    rid = held_run(client)
    (apr,) = client.get(f"/runs/{rid}").json()["approvals"]
    res = client.post(f"/runs/{rid}/approvals/{apr['id']}", json={"decision": "cancelled"})
    assert res.is_success, res.text
    (withdraw,) = linked.requests("withdraw")
    assert_shaped_like("withdraw", withdraw)
    assert withdraw["params"]["arguments"]["call_id"] == HELD_CALL_ID
    (row,) = sql(client, "SELECT withdraw_state FROM approvals WHERE run_id = %s", rid)
    assert row["withdraw_state"] == "done"
