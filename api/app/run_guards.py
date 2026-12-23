"""Checks shared by everything that starts a run or an eval (plan W6 item 10).

- `model_problem`: would this caller's run of this model find a client and a key right
  now? Saying so up front (409 `model_key_missing`) beats a run that fails later on a
  page the person isn't looking at.
- `creation_limits`: the demo allowance and the per-project quota (contract K6,
  app/quotas.py from W7). Until that module is present, only the demo allowance applies.
- `idempotent`: the same Idempotency-Key from the same person names one run or eval,
  so a double click or a retried request doesn't pay twice.
"""

import importlib
from dataclasses import dataclass
from types import ModuleType
from typing import Annotated, Any, Literal

from fastapi import Header, HTTPException, Request, status

from app.config import get_settings
from app.db import DbConn, one
from app.deps import Scope
from app.errors import ApiError
from app.runtime.providers import PROVIDERS, model_ref

Kind = Literal["run", "eval"]

# Printable ASCII without spaces: UUIDs, ULIDs and CI job ids all fit.
IdempotencyKey = Annotated[
    str | None,
    Header(alias="Idempotency-Key", min_length=1, max_length=200, pattern=r"^[!-~]+$"),
]


async def model_problem(request: Request, conn: DbConn, scope: Scope, model: str) -> str | None:
    """Why a run by this caller on `model` can't start, or None when it can.

    Mirrors ModelRouter.resolve without unsealing anything: a static client (fake,
    server-funded Vertex) always runs; a BYOK provider needs a factory, a non-demo
    caller, model keys enabled, and a workspace key or one of the caller's own.
    """
    try:
        ref = model_ref(model)
    except ValueError as exc:
        return str(exc)
    models = request.app.state.models
    if ref.provider in models.static_providers:
        return None
    info = PROVIDERS.get(ref.provider)
    label = info.label if info else ref.provider
    if models.factory(ref.provider) is None:
        return f"{label} isn't configured on this server."
    if scope.is_demo:
        return (
            "Demo sessions run the offline fake models only. Sign in and add a key to use " + label
        )
    keys = request.app.state.keys
    if keys is None:
        return f"Model keys are disabled on this server, so {label} can't run."
    usable = await keys.usable(conn, scope.project, scope.user)
    if ref.provider not in usable:
        return f"No {label} key for you or this workspace. Add one in Settings, then try again."
    return None


async def require_models(request: Request, conn: DbConn, scope: Scope, *models: str) -> None:
    for model in dict.fromkeys(models):
        if reason := await model_problem(request, conn, scope, model):
            raise ApiError(status.HTTP_409_CONFLICT, "model_key_missing", reason)


def _quotas() -> ModuleType | None:
    """W7's app/quotas.py (K6), once merged. Imported by name so this branch stands alone."""
    try:
        return importlib.import_module("app.quotas")
    except ModuleNotFoundError:
        return None


async def creation_limits(conn: DbConn, scope: Scope, kind: Kind) -> None:
    """Inside the transaction that inserts the run or eval."""
    quotas = _quotas()
    if quotas is not None:
        await quotas.check_demo_cap(conn, scope, kind)
        await quotas.check_run_quota(conn, scope, kind)
        return
    if not scope.is_demo:
        return
    settings = get_settings()
    # Serialize the count and insert even across different agents.
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (scope.user,))
    if kind == "run":
        limit = settings.demo_run_limit
        cur = await conn.execute(
            "SELECT count(*) AS n FROM runs WHERE created_by = %s AND eval_id IS NULL",
            (scope.user,),
        )
    else:
        limit = settings.demo_eval_limit
        cur = await conn.execute(
            "SELECT count(*) AS n FROM eval_runs WHERE created_by = %s", (scope.user,)
        )
    if (await one(cur))["n"] >= limit:
        noun = "runs" if kind == "run" else "evals"
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Demo sessions are limited to {limit} {noun}. Sign in to keep going.",
        )


@dataclass(frozen=True)
class Existing:
    id: str
    status: str
    agent_id: str
    detail: dict[str, Any]


async def idempotent(
    conn: DbConn, scope: Scope, table: Literal["runs", "eval_runs"], key: str | None
) -> Existing | None:
    """Inside the creating transaction. Serializes requests that carry the same key, then
    returns what an earlier request with it created, if anything."""
    if key is None:
        return None
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 3))",
        (f"idempotency:{table}:{scope.project}:{scope.user}:{key}",),
    )
    if table == "runs":
        sql = (
            "SELECT id, status, agent_id, input, version_id, playground FROM runs"
            " WHERE project_id = %s AND created_by = %s AND idempotency_key = %s"
        )
    else:
        sql = (
            "SELECT id, status, agent_id, candidate_version_id FROM eval_runs"
            " WHERE project_id = %s AND created_by = %s AND idempotency_key = %s"
        )
    cur = await conn.execute(sql, (scope.project, scope.user, key))
    row = await cur.fetchone()
    if row is None:
        return None
    return Existing(row.pop("id"), row.pop("status"), row.pop("agent_id"), row)


def key_reused() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "idempotency_key_reused",
        "This Idempotency-Key was already used for a different request. Send a new key.",
    )
