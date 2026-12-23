"""Who may promote and roll back: admins and the owner, plus members when the
project's "members may promote" toggle is on (off by default).

Demo sessions act in their own sandbox project, where they may run the whole
release loop. `ensure_can_promote` is called by release.promote and release.rollback
after the agent is found, so a caller from another project still gets 404 first.
"""

from typing import Any

from fastapi import APIRouter, status
from pydantic import BaseModel

from app.db import DbConn
from app.deps import AdminScope, CurrentScope, Pool, Scope
from app.errors import ApiError
from app.settings_audit import record

router = APIRouter(tags=["settings"])


async def members_may_promote(conn: DbConn, project: str) -> bool:
    cur = await conn.execute(
        "SELECT members_may_promote FROM project_settings WHERE project_id = %s", (project,)
    )
    row = await cur.fetchone()
    return bool(row and row["members_may_promote"])


def denied_reason(scope: Scope, members_may: bool) -> str | None:
    """Why this caller can't promote or roll back, or None if they can."""
    if scope.is_demo or scope.is_admin or members_may:
        return None
    if scope.is_service:
        return (
            "This API token needs the admin scope to promote or roll back, unless Release"
            " access lets members do it."
        )
    return "Only workspace admins can promote or roll back in this project."


async def ensure_can_promote(conn: DbConn, scope: Scope) -> None:
    reason = denied_reason(scope, await members_may_promote(conn, scope.project))
    if reason is not None:
        raise ApiError(status.HTTP_403_FORBIDDEN, "promote_not_allowed", reason)


async def _describe(conn: DbConn, scope: Scope) -> dict[str, Any]:
    members_may = await members_may_promote(conn, scope.project)
    reason = denied_reason(scope, members_may)
    return {
        "members_may_promote": members_may,
        "role": scope.role,
        "can_promote": reason is None,
        "promote_denied_reason": reason,
        "can_change": scope.is_admin,
    }


@router.get("/settings/release-access")
async def get_release_access(scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        return await _describe(conn, scope)


class ReleaseAccessBody(BaseModel):
    members_may_promote: bool


@router.put("/settings/release-access")
async def put_release_access(
    body: ReleaseAccessBody, scope: AdminScope, pool: Pool
) -> dict[str, Any]:
    async with pool.connection() as conn, conn.transaction():
        before = await members_may_promote(conn, scope.project)
        await conn.execute(
            "INSERT INTO project_settings (project_id, members_may_promote, updated_by)"
            " VALUES (%s, %s, %s) ON CONFLICT (project_id) DO UPDATE SET"
            " members_may_promote = EXCLUDED.members_may_promote,"
            " updated_by = EXCLUDED.updated_by, updated_at = now()",
            (scope.project, body.members_may_promote, scope.user),
        )
        if before != body.members_may_promote:
            await record(
                conn,
                scope,
                "release_access.set",
                detail={"members_may_promote": {"from": before, "to": body.members_may_promote}},
            )
        return await _describe(conn, scope)
