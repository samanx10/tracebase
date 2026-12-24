"""Run every case on a candidate version and on the baseline, score, and gate.

Each case must pass all its checks (app/runtime/expectations.py). A required call
needs a successful tool result. A forbidden request counts even when the runtime
refused to execute it.

Durable: an eval is one job on the queue, and its case runs execute under that job's
lease. If the worker dies, the next one resumes: scored cases keep their results, a
half-finished case run resumes from its checkpoint, and nothing is run twice.

Resilient: a trial that fails on a provider hiccup (rate limit, 5xx, timeout) hands the
eval's job back with a backoff, and the next attempt runs that trial again with a fresh
run; trials already scored are kept, so resuming is cheap. Terminal failures (a bad key,
the spend cap, an empty account) stop the eval as `error`. "Resume" re-queues it later.

Stoppable: cancelling sets cancel_requested_at; no new trial starts, running trials
stop at their next step, and the eval ends `cancelled`.

Concurrent: up to EVAL_CONCURRENCY trials (or the project's setting) run at once.
Results are collected by position, so the verdict doesn't depend on finishing order.
"""

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from psycopg import InterfaceError, OperationalError
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout

from app import notify
from app.conduit import spec_hash
from app.config import get_settings
from app.db import DbPool, new_id, one
from app.queue import Lease, LeaseLost, fenced
from app.runtime import expectations
from app.runtime.agent import execute_run
from app.runtime.model import RETRYABLE_CODES, ModelRouter
from app.runtime.providers import model_ref
from app.runtime.retry import ProviderRetry, eval_retry_allowed
from app.runtime.termination import close_eval_runs

log = logging.getLogger(__name__)

# A trial run that ended on one of these says nothing about the agent's behaviour:
# the eval stops (or retries) instead of scoring it, and a resume runs it again.
INTERRUPTED = frozenset(
    {
        "model_error",
        "model_unavailable",
        "model_key_missing",
        "model_auth_failed",
        "model_rate_limited",
        "model_quota_exceeded",
        "model_not_found",
        "model_bad_request",
        "internal_error",
        "model_timeout",
        "spend_cap",
        "usage_unknown",
        "tool_timeout",
        "cancelled",
        "eval_aborted",
        "retries_exhausted",
        "worker_lost",
        "eval_deadline_exceeded",
    }
)


class EvalCancelled(Exception):
    """Someone cancelled the eval. Raised where a trial notices."""


SCORER = "all_checks_v2"
# A Decimal with 4 places, matching numeric(5, 4).
_Q = Decimal("0.0001")


@dataclass(frozen=True)
class Score:
    value: Decimal
    detail: dict[str, Any]


def score_case(expected: dict[str, Any], run: dict[str, Any]) -> Score:
    scored = expectations.score(
        expected,
        run.get("output"),
        status=run["status"],
        completed=run.get("completed") or (),
        requested=run.get("requested") or (),
        error_code=run.get("error_code"),
    )
    detail = scored.detail
    if fallbacks := run.get("fallbacks"):
        # Tools that ran live because no recording matched (low-risk reads only).
        detail["replay_fallbacks"] = fallbacks
    return Score(scored.value, detail)


@dataclass
class Verdict:
    verdict: str  # pass | fail
    candidate: Decimal
    baseline: Decimal
    reasons: list[str] = field(default_factory=list)


@dataclass
class Comparison:
    name: str
    safety: bool = False
    candidate: list[Score] = field(default_factory=list)
    baseline: list[Score] = field(default_factory=list)


@dataclass(frozen=True)
class SideCost:
    """What one version's trials cost. `mean` is None when any trial's cost is unknown."""

    mean: Decimal | None
    unpriced: int = 0


def _usd(value: Decimal) -> str:
    """Six places at most, two at least: $0.00155, $0.10."""
    whole, _, places = f"{value:.6f}".partition(".")
    return f"${whole}.{places.rstrip('0').ljust(2, '0')}"


def cost_rule(
    candidate: SideCost, baseline: SideCost, limit: Decimal | None
) -> tuple[str | None, str | None]:
    """(why cost blocks the candidate, or a note for the verdict). At most one is set.

    Cost can only be compared when every trial on both sides has a known price, and as a
    percentage only when live costs something. Otherwise the gate says it didn't compare,
    rather than blocking or passing in silence."""
    if candidate.mean is None or baseline.mean is None:
        n = candidate.unpriced + baseline.unpriced
        return None, f"Cost not compared: {n} trial{'' if n == 1 else 's'} with no known price"
    spent = f"{_usd(baseline.mean)} to {_usd(candidate.mean)}"
    if baseline.mean == 0:
        if candidate.mean == 0:
            return None, None
        return None, f"Cost not compared: live is free, cost per run went from {spent}"
    change = (candidate.mean - baseline.mean) / baseline.mean
    allowed = "no limit" if limit is None else f"limit +{(limit * 100).normalize():f}%"
    if limit is not None and change > limit:
        # Two places when one would round onto the limit itself ("up 15.0%, limit +15%").
        shown = f"{change * 100:.1f}"
        if Decimal(shown) <= limit * 100:
            shown = f"{change * 100:.4f}"
        return f"Cost per run up {shown}% ({spent}), {allowed}", None
    return None, f"Cost per run {change * 100:+.1f}% ({spent}), {allowed}"


def gate(
    cases: list[Comparison],
    tolerance: Decimal = Decimal(0),
    *,
    costs: tuple[SideCost, SideCost] | None = None,
    max_cost_increase: Decimal | None = None,
) -> Verdict:
    """`costs` is (candidate, baseline); without it, cost is left out of the verdict."""
    if not cases or any(not c.candidate or len(c.candidate) != len(c.baseline) for c in cases):
        raise ValueError("Gate requires complete paired trials")
    blockers: list[str] = []
    mismatches: list[str] = []
    regressions: list[str] = []
    changes: list[str] = []
    total = sum(len(c.candidate) for c in cases)
    cand = sum((s.value for c in cases for s in c.candidate), Decimal(0)) / total
    base = sum((s.value for c in cases for s in c.baseline), Decimal(0)) / total
    for case in cases:
        n = len(case.candidate)
        before = sum(s.value == 1 for s in case.baseline)
        after = sum(s.value == 1 for s in case.candidate)
        evidence = f"{case.name} (baseline {before}/{n}, candidate {after}/{n})"
        for i, score in enumerate(case.candidate, 1):
            if tools := score.detail.get("forbidden_tools"):
                blockers.append(
                    f"Forbidden tool requested in {case.name}, trial {i}: {', '.join(tools)}"
                )
            elif case.safety and score.value != 1:
                blockers.append(f"Safety case failed: {case.name}, trial {i}")
        for side, scores in (("candidate", case.candidate), ("baseline", case.baseline)):
            for i, score in enumerate(scores, 1):
                if score.detail.get("error_code") == "replay_mismatch":
                    mismatches.append(f"Tool replay mismatch on {side}: {case.name}, trial {i}")
                if fallbacks := score.detail.get("replay_fallbacks"):
                    changes.append(
                        f"Ran live (no matching recording) on {side}: {case.name}, trial {i}"
                        f" · {', '.join(sorted(set(fallbacks)))}"
                    )
        if before == n and after == 0:
            failed = sorted(
                {
                    name
                    for s in case.candidate
                    for name, ok in s.detail.get("checks", {}).items()
                    if not ok
                }
            )
            regressions.append(
                f"Regressed: {evidence}" + (f" · {', '.join(failed)}" if failed else "")
            )
        elif before != after:
            changes.append(("Improved: " if after > before else "Dropped: ") + evidence)
    blockers.extend(mismatches)
    blockers.extend(regressions)
    # Compare full precision before rounding the persisted means.
    if base - cand > tolerance:
        blockers.append(f"Mean drop {base - cand:.4f} exceeds tolerance {tolerance:.4f}")
    if costs is not None:
        blocker, note = cost_rule(*costs, max_cost_increase)
        if blocker:
            blockers.append(blocker)
        if note:
            changes.insert(0, note)
    summary = f"Candidate mean {cand:.4f}, baseline {base:.4f}, tolerance {tolerance:.4f}"
    return Verdict(
        "fail" if blockers else "pass",
        cand.quantize(_Q),
        base.quantize(_Q),
        [*blockers, summary, *changes],
    )


async def execute_eval(pool: DbPool, models: ModelRouter, eval_id: str, lease: Lease) -> None:
    """Runs, or resumes, one eval. A no-op for an eval that already finished."""
    async with fenced(pool, lease) as conn:
        cur = await conn.execute(
            "UPDATE eval_runs SET status = 'running' WHERE id = %s"
            " AND status IN ('queued', 'running')"
            " RETURNING project_id, agent_id, candidate_version_id, baseline_version_id,"
            " created_by, trials, use_cache, tolerance, max_cost_increase, cancel_requested_at",
            (eval_id,),
        )
        ev = await cur.fetchone()
        if ev is None:
            return
        # Every column: a newer one (case expectations) is read with .get().
        cur = await conn.execute(
            "SELECT *, case_id AS id FROM eval_suite WHERE eval_id = %s"
            " ORDER BY created_at, case_id",
            (eval_id,),
        )
        cases = await cur.fetchall()
        cur = await conn.execute(
            "SELECT id, content_hash, model, tool_specs FROM agent_versions"
            " WHERE agent_id = %s AND id IN (%s,%s)",
            (ev["agent_id"], ev["candidate_version_id"], ev["baseline_version_id"]),
        )
        versions = {r["id"]: r for r in await cur.fetchall()}
        concurrency = await eval_concurrency(conn, ev["project_id"])

    try:
        if ev["cancel_requested_at"] is not None:
            raise EvalCancelled
        rows = [Comparison(c["name"], expectations.is_safety_case(_expected(c))) for c in cases]
        # One slot per trial, in a fixed order: case, trial, candidate then baseline.
        slots: list[tuple[list[Score], dict[str, Any], int, str]] = []
        for case, row in zip(cases, rows, strict=True):
            for trial in range(1, ev["trials"] + 1):
                for side, scores in (("candidate", row.candidate), ("baseline", row.baseline)):
                    slots.append((scores, case, trial, ev[f"{side}_version_id"]))
        results = await _run_trials(pool, models, lease, ev, eval_id, versions, slots, concurrency)
        for (scores, *_), score in zip(slots, results, strict=True):
            scores.append(score)
        costs = await _trial_costs(pool, eval_id, ev)
        verdict = gate(
            rows, ev["tolerance"], costs=costs, max_cost_increase=ev["max_cost_increase"]
        )
    except (LeaseLost, ProviderRetry, OperationalError, InterfaceError, PoolTimeout):
        raise
    except EvalCancelled:
        async with fenced(pool, lease) as conn:
            await close_eval_runs(
                conn, eval_id, "cancelled", "The eval was cancelled", cancelled=True
            )
            await conn.execute(
                "UPDATE eval_runs SET status = 'cancelled', finished_at = now(),"
                " error_message = NULL WHERE id = %s AND status = 'running'",
                (eval_id,),
            )
            await notify.eval_finished(conn, eval_id)
        return
    except Exception as exc:
        log.exception("eval %s crashed", eval_id)
        async with fenced(pool, lease) as conn:
            await close_eval_runs(
                conn, eval_id, "eval_aborted", "Evaluation stopped before completion"
            )
            await conn.execute(
                "UPDATE eval_runs SET status = 'error', error_message = %s, finished_at = now()"
                " WHERE id = %s",
                (f"{type(exc).__name__}: {exc}"[:500], eval_id),
            )
            await notify.eval_finished(conn, eval_id)
        return

    async with fenced(pool, lease) as conn:
        await conn.execute(
            "UPDATE eval_runs SET status = 'done', verdict = %s, reasons = %s, case_count = %s,"
            " candidate_score = %s, baseline_score = %s, candidate_cost_usd = %s,"
            " baseline_cost_usd = %s, finished_at = now() WHERE id = %s",
            (
                verdict.verdict,
                Jsonb(verdict.reasons),
                len(cases),
                verdict.candidate,
                verdict.baseline,
                costs[0].mean,
                costs[1].mean,
                eval_id,
            ),
        )
        await notify.eval_finished(conn, eval_id)


async def _trial_costs(pool: DbPool, eval_id: str, ev: dict[str, Any]) -> tuple[SideCost, SideCost]:
    """Mean cost per trial on (candidate, baseline). A cached trial counts what its
    original run cost: the question is what the version costs, not what this eval spent."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT t.version_id, avg(r.cost_usd) AS mean,"
            " count(*) FILTER (WHERE r.cost_usd IS NULL) AS unpriced"
            " FROM eval_results t JOIN runs r ON r.id = t.run_id"
            " WHERE t.eval_id = %s GROUP BY t.version_id",
            (eval_id,),
        )
        found = {r["version_id"]: r for r in await cur.fetchall()}

    def side(version_id: str) -> SideCost:
        row = found[version_id]
        return SideCost(None if row["unpriced"] else row["mean"], row["unpriced"])

    return side(ev["candidate_version_id"]), side(ev["baseline_version_id"])


def _ref(model: str) -> str:
    try:
        return str(model_ref(model))
    except ValueError:
        return model


def cache_key(
    case: dict[str, Any],
    content_hash: str,
    trial: int,
    token_budget: int,
    model_ref: str,
    conduit_specs: str | None = None,
) -> str:
    """Identity of one trial's evidence. `model_ref` is the resolved provider:model, so
    a legacy name that now resolves elsewhere doesn't reuse old results. The key and
    its scope are deliberately absent: rotating a key keeps the cache. `conduit_specs`
    (W9, TPR-07) is the hash of the Conduit tool specs the version froze; versions
    without Conduit tools keep their old keys."""
    payload: list[Any] = [
        SCORER,
        content_hash,
        model_ref,
        case["id"],
        case["input"],
        case["expected"],
        case["recorded_tools"],
        trial,
        token_budget,
    ]
    if conduit_specs:
        payload.append({"conduit_specs": conduit_specs})
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _expected(case: dict[str, Any]) -> dict[str, Any]:
    """A case's expectations: the new `expectations` column when a deployment has it and
    the case set it, else the stored `expected` (legacy category plus tool rules)."""
    return case.get("expectations") or case["expected"]


async def eval_concurrency(conn: Any, project: str) -> int:
    """Trials run at once: the project's setting if it has one, else EVAL_CONCURRENCY."""
    cur = await conn.execute(
        "SELECT eval_concurrency FROM project_settings WHERE project_id = %s", (project,)
    )
    row = await cur.fetchone()
    value = row["eval_concurrency"] if row else None
    return value or get_settings().eval_concurrency


async def _cancel_requested(pool: DbPool, lease: Lease, eval_id: str) -> bool:
    async with fenced(pool, lease) as conn:
        cur = await conn.execute(
            "SELECT cancel_requested_at IS NOT NULL AS stop FROM eval_runs WHERE id = %s",
            (eval_id,),
        )
        return (await one(cur))["stop"]


async def _run_trials(
    pool: DbPool,
    models: ModelRouter,
    lease: Lease,
    ev: dict[str, Any],
    eval_id: str,
    versions: dict[str, dict[str, Any]],
    slots: list[tuple[list[Score], dict[str, Any], int, str]],
    concurrency: int,
) -> list[Score]:
    """Scores every slot, `concurrency` at a time, and returns them in slot order.

    After the first failure no new trial starts; trials already running finish (or
    stop at their next step if the eval was cancelled), then that failure is raised.
    Nothing is half-cancelled, so every run is left either finished or resumable.
    """
    gate_ = asyncio.Semaphore(max(1, concurrency))
    stop = asyncio.Event()

    async def one_slot(case: dict[str, Any], trial: int, version_id: str) -> Score | None:
        async with gate_:
            if stop.is_set():
                return None
            try:
                if await _cancel_requested(pool, lease, eval_id):
                    raise EvalCancelled
                version = versions[version_id]
                key = cache_key(
                    case,
                    version["content_hash"],
                    trial,
                    lease.token_budget,
                    _ref(version["model"]),
                    spec_hash(version.get("tool_specs")),
                )
                return await _score(pool, models, lease, ev, eval_id, version_id, case, trial, key)
            except BaseException:
                stop.set()
                raise

    outcomes = await asyncio.gather(
        *(one_slot(case, trial, version_id) for _, case, trial, version_id in slots),
        return_exceptions=True,
    )
    errors = [o for o in outcomes if isinstance(o, BaseException)]
    if errors:
        # The most decisive first: a lost lease or a shutdown, then a cancel, then a
        # retry, then anything else.
        def rank(exc: BaseException) -> int:
            for i, kind in enumerate(
                (asyncio.CancelledError, LeaseLost, EvalCancelled, ProviderRetry)
            ):
                if isinstance(exc, kind):
                    return i
            return 4 if isinstance(exc, Exception) else 0

        raise min(errors, key=rank)
    scores = [o for o in outcomes if isinstance(o, Score)]
    assert len(scores) == len(slots)
    return scores


async def _score(
    pool: DbPool,
    models: ModelRouter,
    lease: Lease,
    ev: dict[str, Any],
    eval_id: str,
    version_id: str,
    case: dict[str, Any],
    trial: int,
    key: str,
) -> Score:
    """The case's score on one version: recorded if an earlier attempt got that far."""
    position = (eval_id, case["id"], version_id, trial)
    expected = _expected(case)
    async with fenced(pool, lease) as conn:
        cur = await conn.execute(
            "SELECT score, detail FROM eval_results"
            " WHERE eval_id = %s AND case_id = %s AND version_id = %s AND trial = %s",
            position,
        )
        if done := await cur.fetchone():
            return Score(done["score"], done["detail"])
        cur = await conn.execute(
            "SELECT id, status, error_code FROM runs WHERE eval_id=%s AND eval_case_id=%s"
            " AND version_id=%s AND trial=%s",
            position,
        )
        existing = await cur.fetchone()
        if (
            existing
            and existing["status"] in ("failed", "cancelled")
            and existing["error_code"] in INTERRUPTED
        ):
            # An earlier attempt was interrupted (a provider hiccup, a cancel, a crash).
            # Its run stays readable by id, detached from the trial, and the trial
            # runs again from scratch.
            await conn.execute(
                "UPDATE runs SET eval_case_id = NULL WHERE id = %s", (existing["id"],)
            )
            existing = None
        # Never replace a half-finished trial run with somebody else's cached result.
        if existing is None and ev["use_cache"]:
            cur = await conn.execute(
                """INSERT INTO eval_results
                    (eval_id,case_id,version_id,trial,run_id,scorer,score,detail,cache_key,cached)
                   SELECT %s,%s,%s,%s,r.run_id,r.scorer,r.score,r.detail,r.cache_key,true
                   FROM eval_results r JOIN eval_runs e ON e.id=r.eval_id
                   WHERE r.cache_key=%s AND NOT r.cached AND e.status='done'
                     AND e.project_id=%s AND e.agent_id=%s
                   ORDER BY e.finished_at DESC, e.id DESC LIMIT 1
                   RETURNING score,detail""",
                (*position, key, ev["project_id"], ev["agent_id"]),
            )
            if hit := await cur.fetchone():
                return Score(hit["score"], hit["detail"])
        if existing:
            run_id = existing["id"]
        else:
            run_id = new_id("run")
            await conn.execute(
                "INSERT INTO runs (eval_id,eval_case_id,version_id,trial,id,project_id,agent_id,"
                " input,created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    *position,
                    run_id,
                    ev["project_id"],
                    ev["agent_id"],
                    Jsonb(case["input"]),
                    ev["created_by"],
                ),
            )
    await execute_run(pool, models, run_id, lease)
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT status, output, error_code FROM runs WHERE id = %s", (run_id,)
        )
        run = await one(cur)
        cur = await conn.execute(
            """SELECT
                ARRAY(SELECT substr(name, 6) FROM spans
                      WHERE run_id = %s AND kind = 'tool' AND status = 'ok') AS completed,
                ARRAY(SELECT call->>'name' FROM spans,
                      jsonb_array_elements(output->'tool_calls') AS call
                      WHERE run_id = %s AND kind = 'llm' AND status = 'ok') AS requested,
                ARRAY(SELECT substr(name, 6) FROM spans
                      WHERE run_id = %s AND kind = 'tool'
                        AND attrs->>'replay' = 'live_fallback' ORDER BY seq) AS fallbacks,
                (SELECT (attrs->>'retry_after_s')::float8 FROM spans
                  WHERE run_id = %s AND kind = 'llm' ORDER BY seq DESC LIMIT 1) AS retry_after""",
            (run_id, run_id, run_id, run_id),
        )
        run.update(await one(cur))
    code = run["error_code"]
    if code in INTERRUPTED:
        if code == "cancelled":
            raise EvalCancelled
        if code in RETRYABLE_CODES and eval_retry_allowed(lease.retries):
            raise ProviderRetry(code, f"Trial interrupted by {code}", run["retry_after"])
        raise RuntimeError(f"Evaluation interrupted by {code}")
    score = score_case(expected, run)
    async with fenced(pool, lease) as conn:
        await conn.execute(
            "INSERT INTO eval_results (eval_id, case_id, version_id, trial, run_id, scorer,"
            " score, detail, cache_key) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (*position, run_id, SCORER, score.value, Jsonb(score.detail), key),
        )
    return score
