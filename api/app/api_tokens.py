"""Project API tokens: create, list and revoke (admins, signed in as a person).

    POST   /settings/api-tokens          {name, scopes, expires_in_days?} -> the token, once
    GET    /settings/api-tokens          every token in the project, newest first
    DELETE /settings/api-tokens/{id}     revoke (idempotent)

The token itself (`tbk_<id>_<secret>`) is returned only by POST. Afterwards only its
prefix (`tbk_<id>_`) is ever shown. Tokens can't call these routes themselves
(app/token_auth.py), so a leaked token can't mint or keep replacements alive.
Every create and revoke is written to settings_events in the same transaction.
"""

from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Path, Response, status
from pydantic import BaseModel, Field, field_validator

from app import token_auth
from app.db import one
from app.deps import AdminScope, Pool
from app.errors import ApiError
from app.settings_audit import record

router = APIRouter(tags=["settings"])

TokenId = Annotated[str, Path(pattern=r"^[0-9a-f]{16}$")]
# Active (not revoked, not expired) tokens a project may hold at once.
MAX_ACTIVE_TOKENS = 50

_SELECT = """
SELECT id, name, scopes, created_by, created_at, expires_at, last_used_at,
       revoked_at, revoked_by,
       CASE WHEN revoked_at IS NOT NULL THEN 'revoked'
            WHEN expires_at <= now() THEN 'expired'
            ELSE 'active' END AS status
FROM api_tokens
"""


def _summary(row: dict[str, Any]) -> dict[str, Any]:
    return {**row, "prefix": f"{token_auth.PREFIX}{row['id']}_"}


class TokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[str] = Field(min_length=1, max_length=4)
    # None: never expires. The web form defaults to 90 days.
    expires_in_days: int | None = Field(default=90, ge=1, le=365)

    @field_validator("name")
    @classmethod
    def tidy_name(cls, name: str) -> str:
        name = " ".join(name.split())
        if not name:
            raise ValueError("must not be blank")
        return name

    @field_validator("scopes")
    @classmethod
    def known_scopes(cls, scopes: list[str]) -> list[str]:
        unknown = sorted(set(scopes) - set(token_auth.SCOPES))
        if unknown:
            raise ValueError(
                f"unknown scopes: {', '.join(unknown)} (use {', '.join(token_auth.SCOPES)})"
            )
        # Stored in the canonical order, without repeats.
        return [s for s in token_auth.SCOPES if s in scopes]


@router.get("/settings/api-tokens")
async def list_tokens(scope: AdminScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            _SELECT + " WHERE project_id = %s ORDER BY created_at DESC, id LIMIT 200",
            (scope.project,),
        )
        rows = await cur.fetchall()
    return {"tokens": [_summary(r) for r in rows], "scopes": list(token_auth.SCOPES)}


@router.post("/settings/api-tokens", status_code=status.HTTP_201_CREATED)
async def create_token(body: TokenCreate, scope: AdminScope, pool: Pool) -> dict[str, Any]:
    new = token_auth.generate()
    expires = None if body.expires_in_days is None else timedelta(days=body.expires_in_days)
    async with pool.connection() as conn, conn.transaction():
        # Serialise creates per project so the active-token cap holds under concurrency.
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 17))", (scope.project,)
        )
        cur = await conn.execute(
            "SELECT count(*) AS n FROM api_tokens WHERE project_id = %s"
            " AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now())",
            (scope.project,),
        )
        if (await one(cur))["n"] >= MAX_ACTIVE_TOKENS:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "token_limit",
                f"This project already has {MAX_ACTIVE_TOKENS} active API tokens."
                " Revoke one you no longer use first.",
            )
        cur = await conn.execute(
            "INSERT INTO api_tokens (id, project_id, name, scopes, secret_sha256, created_by,"
            " expires_at) VALUES (%s, %s, %s, %s, %s, %s, now() + %s::interval)"
            " RETURNING id",
            (
                new.id,
                scope.project,
                body.name,
                body.scopes,
                new.secret_sha256,
                scope.user,
                expires,
            ),
        )
        await one(cur)
        cur = await conn.execute(_SELECT + " WHERE id = %s", (new.id,))
        row = await one(cur)
        await record(
            conn,
            scope,
            "api_token.create",
            target=new.id,
            detail={
                "name": body.name,
                "scopes": body.scopes,
                "expires_at": row["expires_at"].isoformat() if row["expires_at"] else None,
            },
        )
    return {**_summary(row), "token": new.token}


@router.delete("/settings/api-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_token(token_id: TokenId, scope: AdminScope, pool: Pool) -> Response:
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "SELECT name, revoked_at FROM api_tokens WHERE project_id = %s AND id = %s FOR UPDATE",
            (scope.project, token_id),
        )
        row = await cur.fetchone()
        if row is None:
            raise ApiError(status.HTTP_404_NOT_FOUND, "token_not_found", "No such API token.")
        if row["revoked_at"] is None:
            await conn.execute(
                "UPDATE api_tokens SET revoked_at = now(), revoked_by = %s WHERE id = %s",
                (scope.user, token_id),
            )
            await record(
                conn, scope, "api_token.revoke", target=token_id, detail={"name": row["name"]}
            )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
