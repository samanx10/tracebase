"""Per-project runtime settings: eval concurrency, the backlog cap and run retention.

    GET /settings/runtime   anyone in the project: the effective values and overrides
    PUT /settings/runtime   workspace admins; null puts a value back to the server default

Each change is recorded in settings_events as `runtime.set`.
"""

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.config import get_settings
from app.deps import AdminScope, CurrentScope, Pool
from app.settings_audit import record

router = APIRouter(tags=["settings"])

FIELDS = ("eval_concurrency", "max_queued_jobs", "run_retention_days")


class RuntimeBody(BaseModel):
    eval_concurrency: int | None = Field(default=None, ge=1, le=16)
    max_queued_jobs: int | None = Field(default=None, ge=1, le=10000)
    run_retention_days: int | None = Field(default=None, ge=1, le=3650)


def _describe(row: dict[str, Any] | None) -> dict[str, Any]:
    settings = get_settings()
    defaults = {
        "eval_concurrency": settings.eval_concurrency,
        "max_queued_jobs": settings.project_max_queued,
        "run_retention_days": settings.run_retention_days,
    }
    overrides = {name: (row or {}).get(name) for name in FIELDS}
    effective = {
        name: overrides[name] if overrides[name] is not None else defaults[name] for name in FIELDS
    }
    return {"effective": effective, "overrides": overrides, "defaults": defaults}


@router.get("/settings/runtime")
async def get_runtime(scope: CurrentScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT eval_concurrency, max_queued_jobs, run_retention_days FROM project_settings"
            " WHERE project_id = %s",
            (scope.project,),
        )
        return {**_describe(await cur.fetchone()), "can_change": scope.is_admin}


@router.put("/settings/runtime")
async def put_runtime(body: RuntimeBody, scope: AdminScope, pool: Pool) -> dict[str, Any]:
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "INSERT INTO project_settings (project_id, eval_concurrency, max_queued_jobs,"
            " run_retention_days, updated_by) VALUES (%s, %s, %s, %s, %s)"
            " ON CONFLICT (project_id) DO UPDATE SET eval_concurrency = excluded.eval_concurrency,"
            " max_queued_jobs = excluded.max_queued_jobs,"
            " run_retention_days = excluded.run_retention_days,"
            " updated_by = excluded.updated_by, updated_at = now()"
            " RETURNING eval_concurrency, max_queued_jobs, run_retention_days",
            (
                scope.project,
                body.eval_concurrency,
                body.max_queued_jobs,
                body.run_retention_days,
                scope.user,
            ),
        )
        row = await cur.fetchone()
        await record(conn, scope, "runtime.set", detail=body.model_dump())
    return {**_describe(row), "can_change": True}
