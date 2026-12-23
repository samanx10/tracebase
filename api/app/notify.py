"""Webhook notifications: an outbox written with the change, delivered by the worker.

Events (A12): `eval.finished` (done, error or cancelled), `approval.requested` (a run
is waiting for a person, here or in Conduit) and `run.failed` (traffic runs only;
eval trial runs are reported through their eval).

`emit` inserts one outbox row per subscribed, enabled endpoint, on the connection of
the transaction that made the change, so a rolled-back change sends nothing and a
committed one is never lost. The worker's Notifier drains due rows: it signs each
body, POSTs it, and on failure retries with a growing backoff up to
WEBHOOK_MAX_ATTEMPTS, then marks the row failed. Delivery is at least once;
receivers de-duplicate on `X-Tracebase-Delivery` (also `id` in the body).

Signature (like Stripe's): `X-Tracebase-Signature: t=<unix seconds>,v1=<hex>` where
v1 = HMAC-SHA256(secret, f"{t}.{raw body}"). Receivers should reject a `t` older
than a few minutes.
"""

import asyncio
import hashlib
import hmac
import importlib
import ipaddress
import json
import logging
import socket
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import InvalidTag
from psycopg.types.json import Jsonb

from app.config import Settings, get_settings
from app.db import DbConn, DbPool
from app.keys import SecretBox

log = logging.getLogger(__name__)

EVENTS = ("eval.finished", "approval.requested", "run.failed")
# Seconds before attempt n+1 (index n-1); the last repeats.
BACKOFF = (10, 30, 120, 600, 1800, 3600, 10800)
# A claimed row is hidden from other workers this long while its POST is in flight.
CLAIM_SECONDS = 120
BATCH = 20
USER_AGENT = "Tracebase-Webhooks/1"


def aad(project: str, endpoint_id: str) -> str:
    return f"{project}|webhook|{endpoint_id}"


def sign(secret: str, timestamp: int, body: bytes) -> str:
    digest = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return f"t={timestamp},v1={digest.hexdigest()}"


def web_link(path: str) -> str:
    """A link into the web app for a payload. The web app's URL is the JWT issuer."""
    return get_settings().auth_issuer.rstrip("/") + path


async def emit(conn: DbConn, project: str, event: str, data: dict[str, Any]) -> int:
    """Queues `event` for every enabled endpoint of the project that subscribed to it.
    Call inside the transaction that made the change. Returns how many were queued."""
    assert event in EVENTS, event
    cur = await conn.execute(
        "INSERT INTO notification_outbox (delivery_id, project_id, endpoint_id, event, payload)"
        " SELECT 'dlv_' || replace(gen_random_uuid()::text, '-', ''), %s, id, %s, %s"
        " FROM webhook_endpoints WHERE project_id = %s AND enabled AND %s = ANY (events)",
        (project, event, Jsonb(data), project, event),
    )
    return cur.rowcount


async def eval_finished(conn: DbConn, eval_id: str) -> int:
    """Emits eval.finished from the eval's row as it stands in this transaction."""
    cur = await conn.execute(
        "SELECT e.id, e.project_id, e.agent_id, a.name AS agent_name, e.status, e.verdict,"
        " e.candidate_score::float8 AS candidate_score,"
        " e.baseline_score::float8 AS baseline_score, e.reasons, e.error_message,"
        " c.number AS candidate_version, b.number AS baseline_version, e.finished_at"
        " FROM eval_runs e JOIN agents a ON a.id = e.agent_id"
        " JOIN agent_versions c ON c.id = e.candidate_version_id"
        " JOIN agent_versions b ON b.id = e.baseline_version_id WHERE e.id = %s",
        (eval_id,),
    )
    ev = await cur.fetchone()
    if ev is None or ev["status"] not in ("done", "error", "cancelled"):
        return 0
    return await emit(
        conn,
        ev["project_id"],
        "eval.finished",
        {
            "eval_id": ev["id"],
            "agent_id": ev["agent_id"],
            "agent_name": ev["agent_name"],
            "status": ev["status"],
            "verdict": ev["verdict"],
            "candidate_version": ev["candidate_version"],
            "baseline_version": ev["baseline_version"],
            "candidate_score": ev["candidate_score"],
            "baseline_score": ev["baseline_score"],
            "reasons": (ev["reasons"] or [])[:10],
            "error_message": ev["error_message"],
            "finished_at": ev["finished_at"].isoformat() if ev["finished_at"] else None,
            "url": web_link(f"/app/evals/{ev['id']}"),
        },
    )


async def run_failed(conn: DbConn, run_id: str) -> int:
    """Emits run.failed for a traffic run that ended failed in this transaction."""
    cur = await conn.execute(
        "SELECT r.id, r.project_id, r.agent_id, a.name AS agent_name, v.number AS version,"
        " r.status, r.error_code, r.error_message, r.eval_id, r.finished_at"
        " FROM runs r JOIN agents a ON a.id = r.agent_id"
        " JOIN agent_versions v ON v.id = r.version_id WHERE r.id = %s",
        (run_id,),
    )
    run = await cur.fetchone()
    if run is None or run["status"] != "failed" or run["eval_id"] is not None:
        return 0
    return await emit(
        conn,
        run["project_id"],
        "run.failed",
        {
            "run_id": run["id"],
            "agent_id": run["agent_id"],
            "agent_name": run["agent_name"],
            "version": run["version"],
            "error_code": run["error_code"],
            "error_message": run["error_message"],
            "finished_at": run["finished_at"].isoformat() if run["finished_at"] else None,
            "url": web_link(f"/app/runs/{run['id']}"),
        },
    )


async def approval_requested(conn: DbConn, approval_id: str) -> int:
    """Emits approval.requested for an approval row inserted in this transaction."""
    cur = await conn.execute(
        "SELECT p.id, p.run_id, p.tool, p.args, p.source, p.external_call_id,"
        " p.requested_at, p.expires_at, r.project_id, r.agent_id, a.name AS agent_name"
        " FROM approvals p JOIN runs r ON r.id = p.run_id JOIN agents a ON a.id = r.agent_id"
        " WHERE p.id = %s",
        (approval_id,),
    )
    row = await cur.fetchone()
    if row is None:
        return 0
    return await emit(
        conn,
        row["project_id"],
        "approval.requested",
        {
            "approval_id": row["id"],
            "run_id": row["run_id"],
            "agent_id": row["agent_id"],
            "agent_name": row["agent_name"],
            "tool": row["tool"],
            "args": row["args"],
            # tracebase: approve on the run page. conduit: approve in Conduit.
            "source": row["source"],
            "conduit_call_id": row["external_call_id"],
            "requested_at": row["requested_at"].isoformat(),
            "expires_at": row["expires_at"].isoformat(),
            "url": web_link(f"/app/runs/{row['run_id']}"),
        },
    )


# ---------------------------------------------------------------- endpoint URL safety


class UnsafeUrl(ValueError):
    """The URL would make this server call itself or a private network."""


async def check_url(url: str, *, allow_private: bool) -> str:
    """The URL, normalised, if the server may POST to it. Raises UnsafeUrl."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise UnsafeUrl("The URL must be http(s) with a host.")
    if parts.username or parts.password:
        raise UnsafeUrl("The URL must not contain credentials.")
    if allow_private:
        return url.strip()
    if parts.scheme != "https":
        raise UnsafeUrl("The URL must use https.")
    host = parts.hostname
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, host, parts.port or 443)
    except OSError:
        raise UnsafeUrl(f"Can't resolve {host}.") from None
    for info in infos:
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise UnsafeUrl(
                f"{host} resolves to a private or local address. Webhooks only go to public"
                " endpoints (the operator can allow private ones)."
            )
    return url.strip()


def _client_factory(settings: Settings) -> Callable[[], httpx.AsyncClient]:
    """W8's safe transport (app/net.py: every connected peer address is checked) when
    this deployment has it; otherwise a plain client, with check_url before each send.
    Either way redirects are not followed."""
    try:
        net = importlib.import_module("app.net")
    except ImportError:
        net = None
    safe = getattr(net, "safe_async_client", None)
    if safe is not None:
        return lambda: safe(
            allow_private=settings.webhook_url_allow_private,
            timeout=settings.webhook_timeout_seconds,
        )
    return lambda: httpx.AsyncClient(
        timeout=settings.webhook_timeout_seconds, follow_redirects=False
    )


# ---------------------------------------------------------------- delivery


class Notifier:
    """Delivers due outbox rows. One per worker process."""

    def __init__(self, box: SecretBox, settings: Settings | None = None):
        self.box = box
        self.settings = settings or get_settings()
        self._client = _client_factory(self.settings)()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def deliver_due(self, pool: DbPool) -> int:
        """Sends every due row once (up to a batch). Returns how many it tried."""
        async with pool.connection() as conn:
            cur = await conn.execute(
                "UPDATE notification_outbox o SET attempts = o.attempts + 1,"
                " next_attempt_at = clock_timestamp() + %s * interval '1 second'"
                " FROM webhook_endpoints w WHERE w.id = o.endpoint_id AND o.id IN ("
                "  SELECT id FROM notification_outbox WHERE status = 'pending'"
                "  AND next_attempt_at <= clock_timestamp() ORDER BY next_attempt_at, id"
                "  LIMIT %s FOR UPDATE SKIP LOCKED)"
                " RETURNING o.id, o.delivery_id, o.project_id, o.event, o.payload, o.attempts,"
                " o.created_at, w.id AS endpoint_id, w.url, w.sealed_secret, w.enabled",
                (CLAIM_SECONDS, BATCH),
            )
            rows = await cur.fetchall()
        if rows:
            await asyncio.gather(*(self._deliver(pool, row) for row in rows))
        return len(rows)

    async def send(
        self, endpoint: dict[str, Any], delivery: dict[str, Any]
    ) -> tuple[int | None, str | None]:
        """POSTs one delivery. Returns (HTTP status or None, error or None)."""
        try:
            secret = self.box.open(
                endpoint["sealed_secret"], aad(endpoint["project_id"], endpoint["id"])
            )
        except InvalidTag:
            return None, "The signing secret can't be opened (was TRACEBASE_SECRETS_KEY changed?)."
        body = json.dumps(
            {
                "id": delivery["delivery_id"],
                "type": delivery["event"],
                "created_at": delivery["created_at"].isoformat(),
                "project_id": endpoint["project_id"],
                "data": delivery["payload"],
            },
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
        try:
            url = await check_url(
                endpoint["url"], allow_private=self.settings.webhook_url_allow_private
            )
        except UnsafeUrl as exc:
            return None, str(exc)
        timestamp = int(time.time())
        try:
            response = await self._client.post(
                url,
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": USER_AGENT,
                    "X-Tracebase-Event": delivery["event"],
                    "X-Tracebase-Delivery": delivery["delivery_id"],
                    "X-Tracebase-Signature": sign(secret, timestamp, body),
                },
            )
        except httpx.TimeoutException:
            return None, "Timed out waiting for the endpoint."
        except httpx.HTTPError as exc:
            return None, f"Couldn't connect: {type(exc).__name__}."
        if 200 <= response.status_code < 300:
            return response.status_code, None
        return response.status_code, f"The endpoint answered {response.status_code}."

    async def _deliver(self, pool: DbPool, row: dict[str, Any]) -> None:
        endpoint = {
            "id": row["endpoint_id"],
            "project_id": row["project_id"],
            "url": row["url"],
            "sealed_secret": row["sealed_secret"],
        }
        if not row["enabled"]:
            status, error = None, "The endpoint is disabled."
        else:
            try:
                status, error = await self.send(endpoint, row)
            except Exception as exc:  # never let one delivery stop the batch
                log.exception("webhook delivery %s failed", row["delivery_id"])
                status, error = None, f"Delivery failed: {type(exc).__name__}."
        attempts = row["attempts"]
        give_up = error is not None and (
            not row["enabled"] or attempts >= self.settings.webhook_max_attempts
        )
        delay = BACKOFF[min(attempts, len(BACKOFF)) - 1]
        async with pool.connection() as conn, conn.transaction():
            await conn.execute(
                "UPDATE notification_outbox SET"
                " status = CASE WHEN %(ok)s THEN 'delivered' WHEN %(give_up)s THEN 'failed'"
                "  ELSE 'pending' END,"
                " delivered_at = CASE WHEN %(ok)s THEN now() END,"
                " next_attempt_at = clock_timestamp() + %(delay)s * interval '1 second',"
                " last_status = %(status)s, last_error = %(error)s WHERE id = %(id)s",
                {
                    "ok": error is None,
                    "give_up": give_up,
                    "delay": delay,
                    "status": status,
                    "error": error[:300] if error else None,
                    "id": row["id"],
                },
            )
            await conn.execute(
                "UPDATE webhook_endpoints SET last_attempt_at = now(), last_status = %s,"
                " last_error = %s WHERE id = %s",
                (status, error[:300] if error else None, row["endpoint_id"]),
            )
        if error:
            log.warning(
                "webhook %s to endpoint %s, attempt %s: %s",
                row["event"],
                row["endpoint_id"],
                attempts,
                error,
            )
