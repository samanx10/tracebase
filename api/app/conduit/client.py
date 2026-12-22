"""A small MCP client for Conduit's gateway (ADR-004, ADR-006 in the Conduit repo).

Conduit serves MCP Streamable HTTP in stateless JSON mode, so every request stands
alone: no initialize handshake, no session id, one JSON-RPC object back. The whole
contract is three calls (a client-credentials token, tools/list, tools/call), so
this is plain httpx rather than an SDK.

Outcomes a run can see from tools/call:
- `ok`: the tool ran; `result` is its structured output.
- a refusal: `{"error": "DENIED"|"INVALID_ARGS"|"RATE_LIMITED"|"NOT_FOUND"|"ERROR",
  "message", "audit_id", "source": "conduit"}`, readable by the model.
- `held`: Conduit wants a person to approve it (PENDING_APPROVAL). The caller parks
  the run and polls `get_call_status`; it must never send the same call again,
  because after a decision an identical call opens a new hold.
"""

import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

TIMEOUT_SECONDS = 30.0
# Refresh a cached token this long before Conduit says it expires.
TOKEN_SLACK_SECONDS = 30.0
ACCEPT = "application/json, text/event-stream"
# Refusal codes Conduit documents; anything else is reported as ERROR.
CODES = {"DENIED", "INVALID_ARGS", "RATE_LIMITED", "NOT_FOUND", "ERROR", "INTERNAL"}


class ConduitUnavailable(Exception):
    """Conduit could not be reached or answered in a way this client can't use."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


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
    expires: float


class ConduitClient:
    def __init__(self, http: httpx.AsyncClient | None = None):
        self._http = http or httpx.AsyncClient(timeout=TIMEOUT_SECONDS)
        self._tokens: dict[tuple[str, str], _Token] = {}
        self._locks: dict[tuple[str, str], asyncio.Lock] = {}

    async def aclose(self) -> None:
        await self._http.aclose()

    # ------------------------------------------------------------------ token

    async def token(self, conn: Connection, *, fresh: bool = False) -> str:
        key = (conn.project, conn.version)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            cached = self._tokens.get(key)
            if cached and not fresh and cached.expires > time.monotonic():
                return cached.value
            # Credentials changed or expired: forget every token this project had.
            for old in [k for k in self._tokens if k[0] == conn.project]:
                del self._tokens[old]
            try:
                res = await self._http.post(
                    f"{conn.url}/oauth/token",
                    data={
                        "grant_type": "client_credentials",
                        "client_id": conn.client_id,
                        "client_secret": conn.client_secret,
                    },
                )
            except httpx.HTTPError as exc:
                raise ConduitUnavailable(
                    "conduit_unreachable",
                    f"Can't reach Conduit at {conn.url} ({type(exc).__name__}).",
                ) from None
            if res.status_code in (400, 401, 403):
                raise ConduitUnavailable(
                    "conduit_auth_failed",
                    "Conduit refused the agent credentials. Check the client id and secret,"
                    " and that the agent isn't revoked.",
                )
            if res.status_code != 200:
                raise ConduitUnavailable(
                    "conduit_unreachable", f"Conduit's token endpoint answered {res.status_code}."
                )
            body = res.json()
            ttl = float(body.get("expires_in") or 600)
            token = _Token(
                body["access_token"], time.monotonic() + max(ttl - TOKEN_SLACK_SECONDS, 1)
            )
            self._tokens[key] = token
            return token.value

    # -------------------------------------------------------------- json-rpc

    async def _rpc(self, conn: Connection, method: str, params: dict[str, Any]) -> dict[str, Any]:
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        for attempt in (0, 1):
            token = await self.token(conn, fresh=attempt == 1)
            try:
                res = await self._http.post(
                    f"{conn.url}/mcp",
                    json=payload,
                    headers={"Authorization": f"Bearer {token}", "Accept": ACCEPT},
                )
            except httpx.HTTPError as exc:
                raise ConduitUnavailable(
                    "conduit_unreachable",
                    f"Can't reach Conduit at {conn.url} ({type(exc).__name__}).",
                ) from None
            if res.status_code == 401 and attempt == 0:
                continue  # revoked or rotated signing key: one fresh token, then give up
            if res.status_code == 401:
                raise ConduitUnavailable("conduit_auth_failed", "Conduit rejected the agent token.")
            if res.status_code != 200:
                raise ConduitUnavailable(
                    "conduit_unreachable", f"Conduit's /mcp answered {res.status_code}."
                )
            body = _json_body(res)
            if "error" in body:
                err = body["error"] or {}
                raise ConduitUnavailable("conduit_protocol", str(err.get("message", err))[:300])
            return body.get("result") or {}
        raise AssertionError("unreachable")

    async def list_tools(self, conn: Connection) -> list[dict[str, Any]]:
        """The tools this agent is granted, plus Conduit's system tools."""
        result = await self._rpc(conn, "tools/list", {})
        tools = []
        for t in result.get("tools", []):
            hints = t.get("annotations") or {}
            tools.append(
                {
                    "name": t["name"],
                    "description": t.get("description") or "",
                    "parameters": t.get("inputSchema") or {"type": "object"},
                    # Conduit marks low-risk tools read-only; anything else may be held.
                    "risk": "low" if hints.get("readOnlyHint") else "high",
                }
            )
        return tools

    async def call(
        self, conn: Connection, name: str, args: dict[str, Any], *, trace_id: str
    ) -> Outcome:
        started = time.perf_counter()
        result = await self._rpc(
            conn,
            "tools/call",
            {"name": name, "arguments": args, "_meta": {"trace_id": trace_id}},
        )
        latency = round((time.perf_counter() - started) * 1000, 2)
        meta = result.get("_meta") or {}
        payload = _payload(result)
        audit_id = _int(meta.get("conduit/audit_id", payload.get("audit_id")))
        decision = meta.get("conduit/decision")
        if not result.get("isError"):
            return Outcome(True, payload, audit_id, decision, latency_ms=latency)
        code = str(payload.get("code") or "ERROR")
        if code == "PENDING_APPROVAL" and payload.get("call_id"):
            hold = Hold(str(payload["call_id"]), _time(payload.get("expires_at")), audit_id)
            return Outcome(False, payload, audit_id, decision, hold, latency)
        return Outcome(
            False,
            {
                "error": code if code in CODES else "ERROR",
                "message": str(payload.get("message") or "")[:500],
                "audit_id": audit_id,
                "source": "conduit",
            },
            audit_id,
            decision,
            latency_ms=latency,
        )

    async def call_status(self, conn: Connection, call_id: str, *, trace_id: str) -> dict[str, Any]:
        """get_call_status for a held call. Raises ConduitUnavailable if Conduit can't say.

        `trace_id` is the run's, so the polls sit in the same audit trail as the call."""
        out = await self.call(conn, "get_call_status", {"call_id": call_id}, trace_id=trace_id)
        if not out.ok:
            raise ConduitUnavailable(
                "conduit_status_" + str(out.result.get("error", "error")).lower(),
                str(out.result.get("message") or "get_call_status failed"),
            )
        return out.result


def _json_body(res: httpx.Response) -> dict[str, Any]:
    if res.headers.get("content-type", "").startswith("text/event-stream"):
        # Stateless JSON mode never streams, but a proxy might re-frame: take the data line.
        for line in res.text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:])
        raise ConduitUnavailable("conduit_protocol", "Empty event stream from Conduit.")
    try:
        return res.json()
    except ValueError:
        raise ConduitUnavailable(
            "conduit_protocol", "Conduit's /mcp did not return JSON."
        ) from None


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
