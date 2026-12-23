"""settings_events: an append-only record of who changed which workspace setting.

Every settings write calls `record` on the same connection, inside the transaction
that makes the change, so a change and its event commit or roll back together. The
table refuses UPDATE, DELETE and TRUNCATE (migration 016).

Details never carry secrets: a key is named by provider, scope and last four
characters, a Conduit connection by URL and client id.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Query
from psycopg.types.json import Jsonb

from app.db import DbConn
from app.deps import AdminScope, Pool, Scope

router = APIRouter(tags=["settings"])

# Actions written today. Others follow the same `area.verb` shape (the table checks it).
ACTIONS = frozenset(
    {
        "model_key.set",
        "model_key.delete",
        "spend_cap.set",
        "conduit.set",
        "conduit.delete",
        "release_access.set",
        "api_token.create",
        "api_token.revoke",
        "webhook.create",
        "webhook.update",
        "webhook.rotate",
        "webhook.delete",
        "runtime.set",
    }
)


async def record(
    conn: DbConn,
    scope: Scope,
    action: str,
    *,
    target: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    await conn.execute(
        "INSERT INTO settings_events (project_id, actor, actor_role, action, target, detail)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (scope.project, scope.user, scope.role, action, target, Jsonb(detail or {})),
    )


@router.get("/settings/events")
async def list_events(
    scope: AdminScope,
    pool: Pool,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before: Annotated[int | None, Query(ge=1)] = None,
) -> dict[str, Any]:
    """Newest first. Pass the last event's id as `before` for the next page."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT id, actor, actor_role, action, target, detail, created_at"
            " FROM settings_events WHERE project_id = %s AND (%s::bigint IS NULL OR id < %s)"
            " ORDER BY id DESC LIMIT %s",
            (scope.project, before, before, limit + 1),
        )
        rows = await cur.fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    return {"events": rows, "next_before": rows[-1]["id"] if more else None}
