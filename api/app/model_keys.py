"""BYOK settings: model keys, the provider catalogue, and the daily spend cap.

Human auth, project from the token, like every other router. Keys are write-only:
responses carry the provider, scope, last four characters and base URL, never the
key. A caller sees workspace keys and their own personal keys, never another
user's. Anonymous demo sessions can read but not write. Members manage their own
personal keys; workspace keys and the spend cap need an admin. Every change is
recorded in settings_events. Contract: docs/BYOK-API.md.
"""

import asyncio
import ipaddress
import socket
from decimal import Decimal
from time import perf_counter
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Path, Query, Request, status
from pydantic import BaseModel, Field, field_validator

from app.config import get_settings
from app.db import DbPool
from app.deps import AdminScope, CurrentScope, Pool, Scope, ensure_role
from app.errors import ApiError
from app.keys import KeyStore
from app.runtime.model import ModelError, ModelRouter, UserMessage
from app.runtime.providers import BYOK_PROVIDERS, PROVIDERS, legacy_gemini_provider
from app.settings_audit import record

router = APIRouter(tags=["settings"])

ByokProvider = Annotated[str, Path(pattern=rf"^({'|'.join(BYOK_PROVIDERS)})$")]
Scope_ = Literal["workspace", "personal"]
VERIFY_TIMEOUT_SECONDS = 30


def _keys(request: Request) -> KeyStore:
    keys: KeyStore | None = request.app.state.keys
    if keys is None:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "byok_disabled",
            "Model keys are disabled on this server (TRACEBASE_SECRETS_KEY is unset).",
        )
    return keys


def _writer(scope: Scope, key_scope: str | None = None) -> None:
    if scope.is_demo:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "demo_read_only",
            "Demo sessions can't store model keys or settings. Sign in to add your own.",
        )
    if key_scope == "workspace":
        # Everyone's runs use the workspace key: changing it is an admin's call.
        ensure_role(scope, "admin")


class KeyBody(BaseModel):
    key: str = Field(min_length=8, max_length=1000)
    scope: Scope_
    base_url: str | None = Field(default=None, max_length=500)

    @field_validator("key")
    @classmethod
    def no_whitespace(cls, key: str) -> str:
        key = key.strip()
        if any(ch.isspace() for ch in key) or len(key) < 8:
            raise ValueError("must be a single token without spaces")
        return key


async def _check_base_url(url: str, *, allow_private: bool | None = None) -> str:
    """Refuse URLs that would make this server call itself or its private network."""
    if allow_private is None:
        allow_private = get_settings().model_base_url_allow_private
    parts = urlsplit(url.strip())
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise ApiError(422, "invalid_base_url", "base_url must be an http(s) URL with a host.")
    if parts.username or parts.password:
        raise ApiError(422, "invalid_base_url", "base_url must not contain credentials.")
    if allow_private:
        return url.strip().rstrip("/")
    if parts.scheme != "https":
        raise ApiError(422, "invalid_base_url", "base_url must use https.")
    host = parts.hostname
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, host, parts.port or 443)
    except OSError:
        raise ApiError(422, "invalid_base_url", f"Can't resolve {host}.") from None
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise ApiError(
                422,
                "invalid_base_url",
                f"{host} resolves to a private or local address. This server only calls"
                " public endpoints (the operator can allow private ones).",
            )
    return url.strip().rstrip("/")


@router.get("/settings/model-keys")
async def list_keys(request: Request, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    keys: KeyStore | None = request.app.state.keys
    if keys is None:
        return {"byok_enabled": False, "insecure_dev_key": False, "keys": []}
    async with pool.connection() as conn:
        rows = await keys.list(conn, scope.project, scope.user)
    return {"byok_enabled": True, "insecure_dev_key": keys.box.insecure, "keys": rows}


@router.put("/settings/model-keys/{provider}")
async def put_key(
    provider: ByokProvider, body: KeyBody, request: Request, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    _writer(scope, body.scope)
    keys = _keys(request)
    base_url = None
    if body.base_url:
        if not PROVIDERS[provider].needs_base_url:
            raise ApiError(422, "invalid_base_url", f"{provider} keys take no base_url.")
        base_url = await _check_base_url(body.base_url)
    async with pool.connection() as conn, conn.transaction():
        saved = await keys.put(
            conn,
            project=scope.project,
            provider=provider,
            scope=body.scope,
            user=scope.user,
            key=body.key,
            base_url=base_url,
        )
        await record(
            conn,
            scope,
            "model_key.set",
            target=provider,
            detail={"scope": body.scope, "last4": saved.get("last4"), "base_url": base_url},
        )
        return saved


@router.delete("/settings/model-keys/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_key(
    provider: ByokProvider,
    scope: CurrentScope,
    request: Request,
    pool: Pool,
    key_scope: Annotated[Scope_, Query(alias="scope")],
) -> None:
    _writer(scope, key_scope)
    keys = _keys(request)
    async with pool.connection() as conn, conn.transaction():
        deleted = await keys.delete(
            conn, project=scope.project, provider=provider, scope=key_scope, user=scope.user
        )
        if deleted:
            await record(
                conn, scope, "model_key.delete", target=provider, detail={"scope": key_scope}
            )
    if not deleted:
        raise ApiError(404, "key_not_found", "No such key.")


@router.post("/settings/model-keys/{provider}/verify")
async def verify_key(
    provider: ByokProvider,
    scope: CurrentScope,
    request: Request,
    pool: Pool,
    key_scope: Annotated[Scope_, Query(alias="scope")],
    model: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
) -> dict[str, Any]:
    """One tiny real call with the stored key, billed to that key (a few tokens)."""
    _writer(scope, key_scope)
    keys = _keys(request)
    async with pool.connection() as conn:
        key = await keys.get(
            conn, project=scope.project, provider=provider, scope=key_scope, user=scope.user
        )
    if key is None:
        raise ApiError(404, "key_not_found", "No such key.")
    models: ModelRouter = request.app.state.models
    factory = models.factory(provider)
    if factory is None:
        raise ApiError(503, "provider_unavailable", f"{provider} isn't enabled on this server.")
    model_id = model or PROVIDERS[provider].verify_model
    assert model_id is not None
    started = perf_counter()
    result: dict[str, Any] = {"provider": provider, "scope": key_scope, "model": model_id}
    try:
        async with asyncio.timeout(VERIFY_TIMEOUT_SECONDS):
            await factory(key).generate(
                model=model_id,
                system="Reply with the single word OK.",
                messages=[UserMessage("ping")],
                tools=[],
                remaining_tokens=256,
            )
    except TimeoutError:
        return {**result, "ok": False, "code": "model_timeout", "message": "No answer in 30s."}
    except ModelError as exc:
        # BudgetExceeded can't happen with this prompt; anything else is the provider's answer.
        return {**result, "ok": False, "code": exc.code, "message": str(exc)}
    return {
        **result,
        "ok": True,
        "code": None,
        "message": None,
        "latency_ms": round((perf_counter() - started) * 1000),
    }


@router.get("/models/providers")
async def list_providers(request: Request, scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    keys: KeyStore | None = request.app.state.keys
    models: ModelRouter = request.app.state.models
    usable: dict[str, set[str]] = {}
    if keys is not None and not scope.is_demo:
        async with pool.connection() as conn:
            usable = await keys.usable(conn, scope.project, scope.user)
    settings = get_settings()
    out = []
    for info in PROVIDERS.values():
        have = usable.get(info.id, set())
        reason = None
        if info.kind == "offline":
            available = info.id in models.static_providers
        elif info.kind == "server":
            available = info.id in models.static_providers
            reason = None if available else "Not configured on this server."
        else:
            available = bool(have) and info.id in models.byok_providers
            if scope.is_demo:
                reason = "Demo sessions run offline models only. Sign in to add a key."
            elif keys is None:
                reason = "Model keys are disabled on this server."
            elif not have:
                reason = f"Add a key for {info.label} in Settings."
        out.append(
            {
                "id": info.id,
                "label": info.label,
                "kind": info.kind,
                "needs_key": info.kind == "byok",
                "needs_base_url": info.needs_base_url,
                "suggested_models": list(info.suggested_models),
                "verify_model": info.verify_model,
                "keys": {"workspace": "workspace" in have, "personal": "personal" in have},
                # Whether a run by the caller would find a client and key right now.
                "available": available,
                "unavailable_reason": None if available else reason,
            }
        )
    return {
        "byok_enabled": keys is not None,
        "providers": out,
        "legacy_aliases": {
            "fake-": "fake:",
            "gemini-": legacy_gemini_provider(
                settings.legacy_gemini_provider, settings.google_cloud_project
            )
            + ":gemini-",
        },
    }


class SpendBody(BaseModel):
    daily_spend_cap_usd: Decimal | None = Field(
        default=None, gt=0, le=Decimal("100000"), decimal_places=2
    )


async def _spend(pool: DbPool, project: str) -> dict[str, Any]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            """SELECT (SELECT daily_spend_cap_usd::float8 FROM project_settings
                       WHERE project_id = %(p)s) AS cap,
                      d.day, coalesce(s.known_usd, 0)::float8 AS known_usd,
                      coalesce(s.unknown_cost_calls, 0) AS unknown_cost_calls
               FROM (SELECT (clock_timestamp() AT TIME ZONE 'UTC')::date AS day) d
               LEFT JOIN project_spend s ON s.project_id = %(p)s AND s.day = d.day""",
            {"p": project},
        )
        row = await cur.fetchone()
    assert row is not None
    return {
        "daily_spend_cap_usd": row["cap"],
        "today": {
            "day": row["day"].isoformat(),
            "known_usd": row["known_usd"],
            "unknown_cost_calls": row["unknown_cost_calls"],
        },
    }


@router.get("/settings/spend")
async def get_spend(scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    return await _spend(pool, scope.project)


@router.put("/settings/spend")
async def put_spend(body: SpendBody, scope: AdminScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "SELECT daily_spend_cap_usd::text AS cap FROM project_settings"
            " WHERE project_id = %s FOR UPDATE",
            (scope.project,),
        )
        row = await cur.fetchone()
        before = row["cap"] if row else None
        await conn.execute(
            "INSERT INTO project_settings (project_id, daily_spend_cap_usd, updated_by)"
            " VALUES (%s, %s, %s) ON CONFLICT (project_id) DO UPDATE SET"
            " daily_spend_cap_usd = EXCLUDED.daily_spend_cap_usd,"
            " updated_by = EXCLUDED.updated_by, updated_at = now()",
            (scope.project, body.daily_spend_cap_usd, scope.user),
        )
        after = None if body.daily_spend_cap_usd is None else f"{body.daily_spend_cap_usd:.2f}"
        if before != after:
            change = {"daily_spend_cap_usd": {"from": before, "to": after}}
            await record(conn, scope, "spend_cap.set", detail=change)
    return await _spend(pool, scope.project)
