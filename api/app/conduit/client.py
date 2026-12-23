"""A small MCP client for Conduit's gateway (ADR-004, ADR-006 in the Conduit repo).

Conduit serves MCP Streamable HTTP in stateless JSON mode, so every request stands
alone: no initialize handshake, no session id, one JSON-RPC object back. The whole
contract is a client-credentials token, tools/list and tools/call (with the system
tools get_call_status and withdraw_call), so this is plain httpx rather than an SDK.
The JSON it relies on is pinned by golden fixtures that Conduit's own tests emit
(conduit/contracts/mcp, copied to tests/contracts/conduit-mcp).

Outcomes a run can see from tools/call:
- `ok`: the tool ran; `result` is its structured output.
- a refusal: `{"error": "DENIED"|"INVALID_ARGS"|"RATE_LIMITED"|"NOT_FOUND"|"ERROR",
  "message", "audit_id", "source": "conduit"}`, readable by the model.
- `held`: Conduit wants a person to approve it (PENDING_APPROVAL). The caller parks
  the run and polls `get_call_status`; it must never send the same call again,
  because after a decision an identical call opens a new hold.

Retries. Every request goes through one policy. A request that never reached Conduit
(connect error) is always retried. Low-risk calls, the token endpoint and the system
tools are safe to repeat, so they are also retried after 502/503/504 and lost
answers. A high-risk call is not: Conduit may have acted on it, so after it was sent
the error is reported (as `transient`) instead. 429, and 503 with Retry-After, are
waited out when Conduit asks for at most a few seconds. Up to three retries, with
jittered backoff.

All HTTP goes through app.net.safe_async_client: a gateway URL that resolves to a
private address is refused at connect time unless CONDUIT_URL_ALLOW_PRIVATE is set.
"""

import asyncio
import json
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

import httpx

from app.conduit.urls import loopback_hint
from app.config import get_settings
from app.net import blocked_reason, safe_async_client

TIMEOUT_SECONDS = 30.0
# Refresh a cached token this long before Conduit says it expires, plus up to
# TOKEN_JITTER_SECONDS more, so many workers don't all refresh at the same moment.
TOKEN_SLACK_SECONDS = 30.0
TOKEN_JITTER_SECONDS = 60.0
ACCEPT = "application/json, text/event-stream"
# Refusal codes Conduit documents; anything else is reported as ERROR.
CODES = {"DENIED", "INVALID_ARGS", "RATE_LIMITED", "NOT_FOUND", "ERROR", "INTERNAL"}
MAX_RETRIES = 3
BACKOFF_SECONDS = 0.25
# Longest Retry-After this client waits out inline; longer is reported as rate limited.
MAX_RETRY_AFTER_SECONDS = 5.0
RETRYABLE_STATUS = (502, 503, 504)

# safe: repeating the request can't do anything twice. once: it might (a high-risk call).
Policy = Literal["safe", "once"]


class ConduitUnavailable(Exception):
    """Conduit could not be reached or answered in a way this client can't use.

    `transient`: it may work if tried again later (unreachable, overloaded, rate
    limited), as opposed to wrong credentials or a URL that isn't a gateway."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        transient: bool = False,
        retry_after: float | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.transient = transient
        self.retry_after = retry_after


@dataclass(frozen=True)
class Connection:
    """A project's connection, unsealed for one call. Never logged or returned."""

    project: str
    url: str
    client_id: str
    client_secret: str = field(repr=False)
    web_url: str | None
    # A new value means new credentials: cached tokens for the old one are dropped.
    version: str
    # Set when this is one agent's own Conduit identity rather than the workspace's.
    agent_id: str | None = None
    # The stored health says the last check failed (clear it once a call works).
    unhealthy: bool = False

    @property
    def scope(self) -> tuple[str, str]:
        return (self.project, self.agent_id or "")


@dataclass(frozen=True)
class CallMeta:
    """Context Conduit stores with a call and shows its approvers (contract K3)."""

    trace_id: str
    trace_url: str | None = None
    caller: dict[str, Any] | None = None
    idempotency_key: str | None = None

    def wire(self) -> dict[str, Any]:
        meta: dict[str, Any] = {"trace_id": self.trace_id}
        if self.trace_url:
            meta["trace_url"] = self.trace_url
        if self.caller:
            meta["caller"] = self.caller
        if self.idempotency_key:
            meta["idempotency_key"] = self.idempotency_key
        return meta


@dataclass(frozen=True)
class Hold:
    call_id: str
    expires_at: datetime | None
    audit_id: int | None


@dataclass(frozen=True)
class Outcome:
    ok: bool
    result: dict[str, Any]
    audit_id: int | None = None
    decision: str | None = None
    hold: Hold | None = None
    latency_ms: float = 0.0


@dataclass
class _Token:
    value: str = field(repr=False)
    refresh_at: float


class ConduitClient:
    def __init__(
        self,
        http: httpx.AsyncClient | None = None,
        *,
        allow_private: bool | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rand: Callable[[], float] = random.random,
    ):
        if http is None:
            if allow_private is None:
                allow_private = get_settings().conduit_url_allow_private
            http = safe_async_client(allow_private=allow_private, timeout=TIMEOUT_SECONDS)
        self._http = http
        self._sleep = sleep
        self._rand = rand
        self._tokens: dict[tuple[str, str, str], _Token] = {}
        self._locks: dict[tuple[str, str, str], asyncio.Lock] = {}

    async def aclose(self) -> None:
        await self._http.aclose()

    def adopt(self, tested: Connection, version: str) -> None:
        """The credentials just tested were saved as `version`: keep the token they got,
        instead of asking Conduit for another one on the first call."""
        token = self._tokens.pop((*tested.scope, tested.version), None)
        if token is not None:
            self._tokens[(*tested.scope, version)] = token

    # ---------------------------------------------------------------- transport

    async def _post(
        self, url: str, *, policy: Policy, timeout: float | None = None, **kwargs: Any
    ) -> httpx.Response:
        """One POST under the retry policy described in the module docstring."""
        attempt = 0
        while True:
            try:
                res = await self._http.post(
                    url, timeout=timeout if timeout is not None else TIMEOUT_SECONDS, **kwargs
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                blocked = blocked_reason(exc)
                if blocked:
                    raise ConduitUnavailable(
                        "conduit_blocked", f"Refused to call Conduit: {blocked}"
                    ) from None
                # Never reached Conduit: safe to try again whatever the call is.
                if attempt < MAX_RETRIES:
                    attempt += 1
                    await self._backoff(attempt)
                    continue
                raise _unreachable(url, exc) from None
            except httpx.HTTPError as exc:
                # Sent, but the answer was lost: only a repeatable request is sent again.
                if policy == "safe" and attempt < MAX_RETRIES:
                    attempt += 1
                    await self._backoff(attempt)
                    continue
                raise _unreachable(url, exc) from None
            if res.status_code == 429 or (res.status_code == 503 and "retry-after" in res.headers):
                wait = _retry_after(res)
                # 429 means Conduit didn't act on it, so any call may be sent again.
                repeatable = res.status_code == 429 or policy == "safe"
                if (
                    repeatable
                    and attempt < MAX_RETRIES
                    and wait is not None
                    and wait <= MAX_RETRY_AFTER_SECONDS
                ):
                    attempt += 1
                    await self._sleep(wait)
                    continue
                raise ConduitUnavailable(
                    "conduit_rate_limited",
                    "Conduit is rate limiting this agent"
                    + (f" (retry in {wait:g} s)." if wait is not None else "."),
                    transient=True,
                    retry_after=wait,
                )
            if res.status_code in RETRYABLE_STATUS and policy == "safe" and attempt < MAX_RETRIES:
                attempt += 1
                await self._backoff(attempt)
                continue
            return res

    async def _backoff(self, attempt: int) -> None:
        await self._sleep(BACKOFF_SECONDS * 2 ** (attempt - 1) * (0.5 + self._rand()))

    # ------------------------------------------------------------------- token

    async def token(self, conn: Connection, *, fresh: bool = False) -> str:
        key = (*conn.scope, conn.version)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            cached = self._tokens.get(key)
            if cached and not fresh and cached.refresh_at > time.monotonic():
                return cached.value
            # Credentials changed or expired: forget every token this identity had.
            for old in [k for k in self._tokens if k[:2] == conn.scope]:
                del self._tokens[old]
            res = await self._post(
                f"{conn.url}/oauth/token",
                policy="safe",
                data={
                    "grant_type": "client_credentials",
                    "client_id": conn.client_id,
                    "client_secret": conn.client_secret,
                },
            )
            if res.status_code in (400, 401, 403):
                raise ConduitUnavailable(
                    "conduit_auth_failed",
                    "Conduit refused the agent credentials. Check the client ID and secret,"
                    " and that the agent isn't revoked in Conduit.",
                )
            if res.status_code in (404, 405):
                raise _not_gateway(conn.url)
            if res.status_code in RETRYABLE_STATUS:
                raise ConduitUnavailable(
                    "conduit_unreachable",
                    f"Conduit's token endpoint answered {res.status_code}. Try again shortly.",
                    transient=True,
                )
            if res.status_code != 200:
                raise ConduitUnavailable(
                    "conduit_protocol",
                    f"Conduit's token endpoint answered {res.status_code}, which this client"
                    " doesn't understand.",
                )
            try:
                body = res.json()
            except ValueError:
                raise _not_gateway(
                    conn.url, "its token endpoint did not answer with JSON"
                ) from None
            value = body.get("access_token") if isinstance(body, dict) else None
            if not isinstance(value, str) or not value:
                raise ConduitUnavailable(
                    "conduit_protocol",
                    "Conduit's token endpoint answered without an access_token.",
                )
            try:
                ttl = float(body.get("expires_in") or 600)
            except (TypeError, ValueError):
                ttl = 600.0
            early = TOKEN_SLACK_SECONDS + self._rand() * min(TOKEN_JITTER_SECONDS, ttl / 4)
            token = _Token(value, time.monotonic() + max(ttl - early, 1))
            self._tokens[key] = token
            return token.value

    # ---------------------------------------------------------------- json-rpc

    async def _rpc(
        self,
        conn: Connection,
        method: str,
        params: dict[str, Any],
        *,
        policy: Policy = "safe",
        timeout: float | None = None,
    ) -> dict[str, Any]:
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        for attempt in (0, 1):
            token = await self.token(conn, fresh=attempt == 1)
            res = await self._post(
                f"{conn.url}/mcp",
                policy=policy,
                timeout=timeout,
                json=payload,
                headers={"Authorization": f"Bearer {token}", "Accept": ACCEPT},
            )
            if res.status_code == 401 and attempt == 0:
                continue  # revoked or rotated signing key: one fresh token, then give up
            if res.status_code == 401:
                raise ConduitUnavailable(
                    "conduit_auth_failed",
                    "Conduit rejected the agent token. The agent may have been revoked in Conduit.",
                )
            if res.status_code in (404, 405):
                raise _not_gateway(conn.url, "it has no /mcp endpoint")
            if res.status_code in RETRYABLE_STATUS:
                raise ConduitUnavailable(
                    "conduit_unreachable",
                    f"Conduit's /mcp answered {res.status_code}.",
                    transient=True,
                )
            if res.status_code != 200:
                raise ConduitUnavailable(
                    "conduit_protocol", f"Conduit's /mcp answered {res.status_code}."
                )
            body = _json_body(res)
            if "error" in body:
                err = body["error"] or {}
                message = err.get("message", err) if isinstance(err, dict) else err
                raise ConduitUnavailable("conduit_protocol", str(message)[:300])
            result = body.get("result")
            return result if isinstance(result, dict) else {}
        raise AssertionError("unreachable")

    async def list_tools(self, conn: Connection) -> list[dict[str, Any]]:
        """The tools this agent is granted, plus Conduit's system tools."""
        result = await self._rpc(conn, "tools/list", {})
        tools = []
        for t in result.get("tools", []):
            if not isinstance(t, dict) or not isinstance(t.get("name"), str):
                raise ConduitUnavailable(
                    "conduit_protocol", "Conduit listed a tool without a name."
                )
            meta = t.get("_meta") or {}
            hints = t.get("annotations") or {}
            risk = meta.get("conduit/risk")
            if risk not in ("low", "high"):
                # Older gateways mark only low-risk tools read-only; anything else may be held.
                risk = "low" if hints.get("readOnlyHint") else "high"
            approval = meta.get("conduit/approval")
            tools.append(
                {
                    "name": t["name"],
                    "description": t.get("description") or "",
                    "parameters": t.get("inputSchema") or {"type": "object"},
                    "risk": risk,
                    "approval": approval if approval in ("none", "required") else None,
                }
            )
        return tools

    async def call(
        self,
        conn: Connection,
        name: str,
        args: dict[str, Any],
        *,
        trace_id: str | None = None,
        meta: CallMeta | None = None,
        risk: str = "high",
        timeout: float | None = None,
    ) -> Outcome:
        """One tools/call. A high-risk call is never sent twice (see Retries above)."""
        if meta is None:
            meta = CallMeta(trace_id=trace_id or "")
        started = time.perf_counter()
        result = await self._rpc(
            conn,
            "tools/call",
            {"name": name, "arguments": args, "_meta": meta.wire()},
            policy="safe" if risk == "low" else "once",
            timeout=timeout,
        )
        latency = round((time.perf_counter() - started) * 1000, 2)
        meta_out = result.get("_meta") or {}
        payload = _payload(result)
        audit_id = _int(meta_out.get("conduit/audit_id", payload.get("audit_id")))
        decision = meta_out.get("conduit/decision")
        if not result.get("isError"):
            return Outcome(True, payload, audit_id, decision, latency_ms=latency)
        code = str(payload.get("code") or "ERROR")
        if code == "PENDING_APPROVAL" and payload.get("call_id"):
            hold = Hold(str(payload["call_id"]), _time(payload.get("expires_at")), audit_id)
            return Outcome(False, payload, audit_id, decision, hold, latency)
        refusal: dict[str, Any] = {
            "error": code if code in CODES else "ERROR",
            "message": str(payload.get("message") or "")[:500],
            "audit_id": audit_id,
            "source": "conduit",
        }
        retry_ms = payload.get("retry_after_ms", meta_out.get("conduit/retry_after_ms"))
        if code == "RATE_LIMITED" and _int(retry_ms) is not None:
            refusal["retry_after_ms"] = _int(retry_ms)
        return Outcome(False, refusal, audit_id, decision, latency_ms=latency)

    async def _system(
        self,
        conn: Connection,
        tool: str,
        args: dict[str, Any],
        *,
        trace_id: str,
        timeout: float | None,
    ) -> dict[str, Any]:
        out = await self.call(
            conn, tool, args, meta=CallMeta(trace_id=trace_id), risk="low", timeout=timeout
        )
        if not out.ok:
            code = str(out.result.get("error", "error")).lower()
            raise ConduitUnavailable(
                f"conduit_{'status' if tool == 'get_call_status' else 'withdraw'}_{code}",
                str(out.result.get("message") or f"{tool} failed"),
                transient=code in ("rate_limited", "internal"),
            )
        return out.result

    async def call_status(
        self, conn: Connection, call_id: str, *, trace_id: str, timeout: float | None = None
    ) -> dict[str, Any]:
        """get_call_status for a held call. Raises ConduitUnavailable if Conduit can't say.

        `trace_id` is the run's, so the polls sit in the same audit trail as the call."""
        return await self._system(
            conn, "get_call_status", {"call_id": call_id}, trace_id=trace_id, timeout=timeout
        )

    async def withdraw(
        self,
        conn: Connection,
        call_id: str,
        *,
        reason: str,
        trace_id: str,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """withdraw_call (contract K3): idempotent; returns the call's status view."""
        return await self._system(
            conn,
            "withdraw_call",
            {"call_id": call_id, "reason": reason[:500]},
            trace_id=trace_id,
            timeout=timeout,
        )


def _unreachable(url: str, exc: Exception) -> ConduitUnavailable:
    message = f"Can't reach Conduit at {url} ({type(exc).__name__})."
    return ConduitUnavailable(
        "conduit_unreachable", message + (loopback_hint(url) or ""), transient=True
    )


def _not_gateway(url: str, why: str = "/oauth/token isn't there") -> ConduitUnavailable:
    return ConduitUnavailable(
        "conduit_not_gateway",
        f"{url} doesn't look like a Conduit gateway: {why}. Use the gateway's address"
        " (Conduit shows it with the agent's credentials), not Conduit's web app.",
    )


def _retry_after(res: httpx.Response) -> float | None:
    value = res.headers.get("retry-after")
    if value is None:
        return None
    try:
        return max(float(value), 0.0)
    except ValueError:
        return None  # an HTTP date: too far away to wait inline anyway


def _json_body(res: httpx.Response) -> dict[str, Any]:
    if res.headers.get("content-type", "").startswith("text/event-stream"):
        # Stateless JSON mode never streams, but a proxy might re-frame: take the data line.
        for line in res.text.splitlines():
            if line.startswith("data:"):
                try:
                    value = json.loads(line[5:])
                except ValueError:
                    break
                if isinstance(value, dict):
                    return value
                break
        raise ConduitUnavailable(
            "conduit_protocol", "Empty or malformed event stream from Conduit."
        )
    try:
        value = res.json()
    except ValueError:
        raise ConduitUnavailable(
            "conduit_protocol", "Conduit's /mcp did not return JSON."
        ) from None
    if not isinstance(value, dict):
        raise ConduitUnavailable("conduit_protocol", "Conduit's /mcp returned a non-object.")
    return value


def _payload(result: dict[str, Any]) -> dict[str, Any]:
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured
    for item in result.get("content") or []:
        if item.get("type") == "text":
            try:
                value = json.loads(item.get("text") or "null")
            except ValueError:
                return {"text": item.get("text")}
            return value if isinstance(value, dict) else {"value": value}
    return {}


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
