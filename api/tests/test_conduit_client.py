"""ConduitClient on its own, against httpx.MockTransport: URL normalisation, the
token endpoint's protocol errors, the retry policy by risk, Retry-After, and risk
read from Conduit's tool _meta. No database, no network."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.conduit.client import CallMeta, ConduitClient, ConduitUnavailable, Connection
from app.conduit.urls import UrlProblem, gateway_url, web_url

CONN = Connection(
    project="prj_1",
    url="https://conduit.example.com",
    client_id="agent-1",
    client_secret="secret-1234",
    web_url=None,
    version="v1",
)


# ---------------------------------------------------------------- URLs


@pytest.mark.parametrize(
    ("raw", "url", "notice"),
    [
        ("https://conduit.example.com", "https://conduit.example.com", None),
        ("  https://conduit.example.com/  ", "https://conduit.example.com", None),
        ("http://localhost:8001", "http://localhost:8001", None),
        ("https://conduit.example.com/mcp", "https://conduit.example.com", "/mcp"),
        ("https://conduit.example.com/mcp/", "https://conduit.example.com", "/mcp"),
        ("http://host:8001/oauth/token", "http://host:8001", "/oauth/token"),
    ],
)
def test_gateway_urls_are_normalised(raw, url, notice):
    out = gateway_url(raw)
    assert out.url == url
    assert (out.notice is None) if notice is None else (notice in (out.notice or ""))


@pytest.mark.parametrize(
    ("raw", "says"),
    [
        ("conduit.example.com", "http://"),
        ("ftp://conduit.example.com", "http://"),
        ("https://u:p@conduit.example.com", "user name"),
        ("https://conduit.example.com/?x=1", "? or #"),
        ("https://conduit.example.com/#frag", "? or #"),
        ("https://conduit.example.com/api", "without a path"),
        ("https://conduit.example.com/app/agents", "without a path"),
    ],
)
def test_bad_gateway_urls_are_refused_with_the_field(raw, says):
    with pytest.raises(UrlProblem) as err:
        gateway_url(raw)
    assert err.value.field == "url" and says in err.value.message


def test_web_urls_are_links_only():
    assert web_url(None) is None and web_url("  ") is None
    assert web_url("http://localhost:3001/") == "http://localhost:3001"
    assert web_url("https://conduit.example.com/app") == "https://conduit.example.com"
    with pytest.raises(UrlProblem) as err:
        web_url("javascript:alert(1)")
    assert err.value.field == "web_url"


# ---------------------------------------------------------------- harness


Handler = Callable[[httpx.Request], httpx.Response]


def client_with(handler: Handler, sleeps: list[float] | None = None) -> ConduitClient:
    async def sleep(seconds: float) -> None:
        if sleeps is not None:
            sleeps.append(seconds)

    async def respond(request: httpx.Request) -> httpx.Response:
        return handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    return ConduitClient(http, sleep=sleep, rand=lambda: 0.5)


def token_ok(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"access_token": "tok", "expires_in": 600})


def rpc(result: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": result})


def tool_result(payload: dict[str, Any], *, error: bool = False) -> dict[str, Any]:
    return {
        "_meta": {"conduit/audit_id": 7},
        "content": [{"type": "text", "text": json.dumps(payload)}],
        "structuredContent": payload,
        "isError": error,
    }


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# ---------------------------------------------------------------- token


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (httpx.Response(401, json={"error": "invalid_client"}), "conduit_auth_failed"),
        (httpx.Response(404, text="Not Found"), "conduit_not_gateway"),
        (httpx.Response(200, text="<html>Conduit web</html>"), "conduit_not_gateway"),
        (httpx.Response(200, json={"token": "x"}), "conduit_protocol"),
        (httpx.Response(200, json=["x"]), "conduit_protocol"),
        (httpx.Response(418), "conduit_protocol"),
    ],
)
def test_token_errors_say_what_is_wrong(response, code):
    client = client_with(lambda _: response)
    with pytest.raises(ConduitUnavailable) as err:
        run(client.token(CONN))
    assert err.value.code == code
    assert not err.value.transient
    if code == "conduit_not_gateway":
        assert "doesn't look like a Conduit gateway" in err.value.message


def test_token_endpoint_is_retried_and_then_reported_transient():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(503)

    sleeps: list[float] = []
    client = client_with(handler, sleeps)
    with pytest.raises(ConduitUnavailable) as err:
        run(client.token(CONN))
    assert err.value.code == "conduit_unreachable" and err.value.transient
    assert len(seen) == 4 and len(sleeps) == 3  # three retries, backoff doubling
    assert sleeps == sorted(sleeps) and sleeps[0] > 0


def test_tokens_are_cached_per_identity_and_refreshed_early():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return token_ok(request)

    client = client_with(handler)
    run(client.token(CONN))
    run(client.token(CONN))
    assert len(calls) == 1
    other = Connection(**{**CONN.__dict__, "agent_id": "agt_000000000001"})
    run(client.token(other))
    assert len(calls) == 2  # an agent's own identity has its own token
    # Refreshed between 30 s and 30 s + jitter before expiry, never at expiry.
    token = client._tokens[(*CONN.scope, CONN.version)]
    import time

    left = token.refresh_at - time.monotonic()
    assert 600 - 30 - 60 - 1 <= left <= 600 - 30


# ---------------------------------------------------------------- retries by risk


def mcp_handler(statuses: list[int], result: dict[str, Any], seen: list[dict[str, Any]]):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/token":
            return token_ok(request)
        seen.append(json.loads(request.content))
        if statuses:
            status = statuses.pop(0)
            return httpx.Response(status, headers={"Retry-After": "1"} if status == 429 else {})
        return rpc(result)

    return handler


def test_low_risk_calls_retry_gateway_errors():
    seen: list[dict[str, Any]] = []
    client = client_with(mcp_handler([502, 503, 504], tool_result({"hits": []}), seen))
    out = run(client.call(CONN, "search_documents", {"query": "x"}, trace_id="r", risk="low"))
    assert out.ok and len(seen) == 4


def test_high_risk_calls_are_never_sent_twice_after_a_gateway_error():
    seen: list[dict[str, Any]] = []
    client = client_with(mcp_handler([502], tool_result({}), seen))
    with pytest.raises(ConduitUnavailable) as err:
        run(client.call(CONN, "reset_password", {"email": "a"}, trace_id="r", risk="high"))
    assert err.value.transient and len(seen) == 1


def test_connect_errors_are_retried_for_any_risk():
    attempts = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/token":
            return token_ok(request)
        attempts.append(1)
        if len(attempts) < 3:
            raise httpx.ConnectError("refused", request=request)
        return rpc(tool_result({"status": "held"}))

    client = client_with(handler)
    out = run(client.call(CONN, "reset_password", {}, trace_id="r", risk="high"))
    assert out.ok and len(attempts) == 3


def test_a_read_timeout_on_a_high_risk_call_is_not_retried():
    attempts = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/token":
            return token_ok(request)
        attempts.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    client = client_with(handler)
    with pytest.raises(ConduitUnavailable) as err:
        run(client.call(CONN, "reset_password", {}, trace_id="r", risk="high"))
    assert err.value.code == "conduit_unreachable" and err.value.transient
    assert len(attempts) == 1


def test_429_waits_out_a_short_retry_after_then_reports_rate_limited():
    seen: list[dict[str, Any]] = []
    sleeps: list[float] = []
    client = client_with(mcp_handler([429], tool_result({"ok": 1}), seen), sleeps)
    out = run(client.call(CONN, "reset_password", {}, trace_id="r", risk="high"))
    assert out.ok and sleeps == [1.0] and len(seen) == 2

    def long_wait(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/token":
            return token_ok(request)
        return httpx.Response(429, headers={"Retry-After": "30"})

    with pytest.raises(ConduitUnavailable) as err:
        run(client_with(long_wait).call(CONN, "search_documents", {}, trace_id="r", risk="low"))
    assert err.value.code == "conduit_rate_limited" and err.value.retry_after == 30


def test_rate_limited_refusals_keep_retry_after_ms():
    payload = {"code": "RATE_LIMITED", "message": "slow down", "retry_after_ms": 1500}
    client = client_with(mcp_handler([], tool_result(payload, error=True), []))
    out = run(client.call(CONN, "search_documents", {}, trace_id="r", risk="low"))
    assert not out.ok and out.result["error"] == "RATE_LIMITED"
    assert out.result["retry_after_ms"] == 1500


def test_mcp_404_means_not_a_gateway_and_bad_json_is_protocol():
    def not_found(request: httpx.Request) -> httpx.Response:
        return token_ok(request) if request.url.path == "/oauth/token" else httpx.Response(404)

    with pytest.raises(ConduitUnavailable) as err:
        run(client_with(not_found).list_tools(CONN))
    assert err.value.code == "conduit_not_gateway"

    def garbage(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/token":
            return token_ok(request)
        return httpx.Response(200, text="nope", headers={"content-type": "text/plain"})

    with pytest.raises(ConduitUnavailable) as err:
        run(client_with(garbage).list_tools(CONN))
    assert err.value.code == "conduit_protocol"


# ---------------------------------------------------------------- meta and risk


def test_call_meta_carries_trace_url_caller_and_idempotency_key():
    seen: list[dict[str, Any]] = []
    client = client_with(mcp_handler([], tool_result({}), seen))
    meta = CallMeta(
        trace_id="run_1",
        trace_url="https://tb.example/app/runs/run_1",
        caller={"product": "tracebase", "agent": "it-triage", "version": "v2"},
        idempotency_key="run_1:2:0",
    )
    run(client.call(CONN, "search_documents", {"q": 1}, meta=meta, risk="low"))
    assert seen[0]["params"]["_meta"] == {
        "trace_id": "run_1",
        "trace_url": "https://tb.example/app/runs/run_1",
        "caller": {"product": "tracebase", "agent": "it-triage", "version": "v2"},
        "idempotency_key": "run_1:2:0",
    }


def test_risk_comes_from_conduit_meta_with_the_read_only_hint_as_fallback():
    tools = [
        # Conduit's own word wins over the hint.
        {"name": "a", "annotations": {"readOnlyHint": True}, "_meta": {"conduit/risk": "high"}},
        {"name": "b", "_meta": {"conduit/risk": "low", "conduit/approval": "none"}},
        {"name": "c", "annotations": {"readOnlyHint": True}},
        {"name": "d", "annotations": {}},
        {"name": "e", "_meta": {"conduit/risk": "medium"}},
    ]
    client = client_with(mcp_handler([], {"tools": tools}, []))
    listed = {t["name"]: (t["risk"], t["approval"]) for t in run(client.list_tools(CONN))}
    assert listed == {
        "a": ("high", None),
        "b": ("low", "none"),
        "c": ("low", None),
        "d": ("high", None),
        "e": ("high", None),
    }


def test_a_blocked_address_is_refused_not_retried():
    client = ConduitClient(allow_private=False)
    local = Connection(**{**CONN.__dict__, "url": "http://127.0.0.1:9"})
    with pytest.raises(ConduitUnavailable) as err:
        run(client.token(local))
    assert err.value.code == "conduit_blocked" and "private or local" in err.value.message
