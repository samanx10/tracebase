"""Webhook endpoints for a project (TPR-19): workspace admins add, change, test and
remove them; the worker delivers events to them (app/notify.py).

The signing secret is generated here, returned once (on create and on rotate) and
sealed at rest; afterwards only its last four characters are shown. Every change is
recorded in settings_events. Without TRACEBASE_SECRETS_KEY there is nothing to seal
secrets with, so webhooks are off (503 `webhooks_disabled` on writes).
"""

import secrets
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Path, Query, Request, Response, status
from pydantic import BaseModel, Field, field_validator

from app.config import get_settings
from app.db import DbConn, new_id, one
from app.deps import AdminScope, Pool, Scope
from app.errors import ApiError
from app.keys import KeyStore, SecretBox
from app.notify import EVENTS, Notifier, UnsafeUrl, aad, check_url
from app.settings_audit import record

router = APIRouter(tags=["webhooks"])

EndpointId = Annotated[str, Path(pattern=r"^whk_[0-9a-f]{12}$")]
MAX_ENDPOINTS = 10

FIELDS = (
    "id, url, description, events, enabled, secret_last4, created_by, created_at,"
    " updated_at, last_attempt_at, last_status, last_error"
)


class EndpointBody(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    events: list[str] = Field(min_length=1, max_length=len(EVENTS))
    description: str | None = Field(default=None, max_length=200)
    enabled: bool = True

    @field_validator("events")
    @classmethod
    def known_events(cls, events: list[str]) -> list[str]:
        unknown = sorted(set(events) - set(EVENTS))
        if unknown:
            raise ValueError(f"unknown events: {', '.join(unknown)}")
        return sorted(set(events))

    @field_validator("description")
    @classmethod
    def tidy(cls, value: str | None) -> str | None:
        value = " ".join(value.split()) if value else None
        return value or None


def _box(request: Request) -> SecretBox:
    keys: KeyStore | None = request.app.state.keys
    if keys is None:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "webhooks_disabled",
            "Webhooks are disabled on this server (TRACEBASE_SECRETS_KEY is unset).",
        )
    return keys.box


async def _url(url: str) -> str:
    try:
        return await check_url(url, allow_private=get_settings().webhook_url_allow_private)
    except UnsafeUrl as exc:
        raise ApiError(422, "invalid_url", str(exc)) from None


def _new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


async def _endpoint(conn: DbConn, scope: Scope, endpoint_id: str) -> dict[str, Any]:
    cur = await conn.execute(
        f"SELECT {FIELDS} FROM webhook_endpoints WHERE id = %s AND project_id = %s",
        (endpoint_id, scope.project),
    )
    row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "not_found", "Webhook not found")
    return row


def _host(url: str) -> str:
    return urlsplit(url).hostname or ""


@router.get("/settings/webhooks")
async def list_endpoints(request: Request, scope: AdminScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            f"SELECT {FIELDS} FROM webhook_endpoints WHERE project_id = %s ORDER BY created_at",
            (scope.project,),
        )
        rows = await cur.fetchall()
    return {
        "enabled": request.app.state.keys is not None,
        "events": list(EVENTS),
        "endpoints": rows,
    }


@router.post("/settings/webhooks", status_code=status.HTTP_201_CREATED)
async def create_endpoint(
    body: EndpointBody, request: Request, scope: AdminScope, pool: Pool
) -> dict[str, Any]:
    box = _box(request)
    url = await _url(body.url)
    endpoint_id = new_id("whk")
    secret = _new_secret()
    async with pool.connection() as conn, conn.transaction():
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 2))", (f"webhooks:{scope.project}",)
        )
        cur = await conn.execute(
            "SELECT count(*) AS n FROM webhook_endpoints WHERE project_id = %s", (scope.project,)
        )
        if (await one(cur))["n"] >= MAX_ENDPOINTS:
            raise ApiError(
                409, "too_many_webhooks", f"A workspace can have up to {MAX_ENDPOINTS} webhooks."
            )
        await conn.execute(
            "INSERT INTO webhook_endpoints (id, project_id, url, description, events,"
            " sealed_secret, secret_last4, enabled, created_by, updated_by)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                endpoint_id,
                scope.project,
                url,
                body.description,
                body.events,
                box.seal(secret, aad(scope.project, endpoint_id)),
                secret[-4:],
                body.enabled,
                scope.user,
                scope.user,
            ),
        )
        await record(
            conn,
            scope,
            "webhook.create",
            target=endpoint_id,
            detail={"host": _host(url), "events": body.events, "enabled": body.enabled},
        )
        row = await _endpoint(conn, scope, endpoint_id)
    # The only time the secret is shown.
    return {**row, "secret": secret}


@router.put("/settings/webhooks/{endpoint_id}")
async def update_endpoint(
    endpoint_id: EndpointId, body: EndpointBody, scope: AdminScope, pool: Pool
) -> dict[str, Any]:
    # Another project's id is 404 before anything else is said about the request.
    async with pool.connection() as conn:
        await _endpoint(conn, scope, endpoint_id)
    url = await _url(body.url)
    async with pool.connection() as conn, conn.transaction():
        before = await _endpoint(conn, scope, endpoint_id)
        await conn.execute(
            "UPDATE webhook_endpoints SET url = %s, description = %s, events = %s, enabled = %s,"
            " updated_by = %s, updated_at = now() WHERE id = %s",
            (url, body.description, body.events, body.enabled, scope.user, endpoint_id),
        )
        changed = {
            name: getattr(body, name)
            for name in ("events", "enabled")
            if before[name] != getattr(body, name)
        }
        if before["url"] != url:
            changed["host"] = _host(url)
        await record(conn, scope, "webhook.update", target=endpoint_id, detail=changed)
        return await _endpoint(conn, scope, endpoint_id)


@router.post("/settings/webhooks/{endpoint_id}/rotate")
async def rotate_secret(
    endpoint_id: EndpointId, request: Request, scope: AdminScope, pool: Pool
) -> dict[str, Any]:
    secret = _new_secret()
    async with pool.connection() as conn, conn.transaction():
        await _endpoint(conn, scope, endpoint_id)
        box = _box(request)
        await conn.execute(
            "UPDATE webhook_endpoints SET sealed_secret = %s, secret_last4 = %s,"
            " updated_by = %s, updated_at = now() WHERE id = %s",
            (
                box.seal(secret, aad(scope.project, endpoint_id)),
                secret[-4:],
                scope.user,
                endpoint_id,
            ),
        )
        await record(conn, scope, "webhook.rotate", target=endpoint_id)
        row = await _endpoint(conn, scope, endpoint_id)
    return {**row, "secret": secret}


@router.delete("/settings/webhooks/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_endpoint(endpoint_id: EndpointId, scope: AdminScope, pool: Pool) -> Response:
    async with pool.connection() as conn, conn.transaction():
        before = await _endpoint(conn, scope, endpoint_id)
        await conn.execute("DELETE FROM webhook_endpoints WHERE id = %s", (endpoint_id,))
        await record(
            conn, scope, "webhook.delete", target=endpoint_id, detail={"host": _host(before["url"])}
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/settings/webhooks/{endpoint_id}/test")
async def send_test(
    endpoint_id: EndpointId, request: Request, scope: AdminScope, pool: Pool
) -> dict[str, Any]:
    """Sends one `webhook.test` event now, outside the outbox, and reports the answer."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT id, project_id, url, sealed_secret, now() AS now FROM webhook_endpoints"
            " WHERE id = %s AND project_id = %s",
            (endpoint_id, scope.project),
        )
        endpoint = await cur.fetchone()
    if endpoint is None:
        raise ApiError(404, "not_found", "Webhook not found")
    _box(request)
    notifier: Notifier | None = request.app.state.notifier
    assert notifier is not None  # present whenever the secrets box is
    delivery = {
        "delivery_id": new_id("dlv_test"),
        "event": "webhook.test",
        "created_at": endpoint["now"],
        "payload": {"message": "A test event from Tracebase.", "sent_by": scope.user},
    }
    code, error = await notifier.send(endpoint, delivery)
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE webhook_endpoints SET last_attempt_at = now(), last_status = %s,"
            " last_error = %s WHERE id = %s",
            (code, error[:300] if error else None, endpoint_id),
        )
    return {"ok": error is None, "status": code, "error": error}


@router.get("/settings/webhooks/{endpoint_id}/deliveries")
async def list_deliveries(
    endpoint_id: EndpointId,
    scope: AdminScope,
    pool: Pool,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    async with pool.connection() as conn:
        await _endpoint(conn, scope, endpoint_id)
        cur = await conn.execute(
            "SELECT delivery_id, event, status, attempts, last_status, last_error, created_at,"
            " delivered_at, next_attempt_at FROM notification_outbox"
            " WHERE endpoint_id = %s ORDER BY id DESC LIMIT %s",
            (endpoint_id, limit),
        )
        return {"deliveries": await cur.fetchall()}
