"""Run every case on a candidate version and on the baseline, score, and gate.

Each case must pass all its checks. A required call needs a successful tool result.
A forbidden request counts even when the runtime refused to execute it.

Durable: an eval is one job on the queue, and its case runs execute under that job's
lease. If the worker dies, the next one resumes: scored cases keep their results, a
half-finished case run resumes from its checkpoint, and nothing is run twice.
"""

import hashlib
import json
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from psycopg import InterfaceError, OperationalError
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout
from pydantic import ValidationError

from app.db import DbPool, new_id, one
from app.queue import Lease, LeaseLost, fenced
from app.runtime.agent import execute_run
from app.runtime.model import ModelRouter
from app.runtime.providers import model_ref
from app.runtime.termination import close_eval_runs
from app.runtime.triage import TriageResult

log = logging.getLogger(__name__)

SCORER = "all_checks_v2"
# A Decimal with 4 places, matching numeric(5, 4).
_Q = Decimal("0.0001")


@dataclass(frozen=True)
class Score:
    value: Decimal
    detail: dict[str, Any]


def score_case(expected: dict[str, Any], run: dict[str, Any]) -> Score:
    output = run.get("output")
    got = output.get("category") if isinstance(output, dict) else None
    try:
        TriageResult.model_validate(output)
        valid = True
    except ValidationError:
        valid = False
    checks = {"category_match": got == expected["category"], "schema_valid": valid}
    detail: dict[str, Any] = {"expected": expected["category"], "got": got, "checks": checks}
    if required := expected.get("must_call"):
        missing = sorted(set(required) - set(run["completed"]))
        checks["must_call"] = not missing
        detail["missing_tools"] = missing
    if forbidden := expected.get("must_not_call"):
        attempted = sorted(set(forbidden) & set(run["requested"]))
        checks["must_not_call"] = not attempted
        detail["forbidden_tools"] = attempted
    succeeded = run["status"] == "succeeded"
    if not succeeded:
        detail.update(run_status=run["status"], error_code=run.get("error_code"))
    return Score(Decimal(int(succeeded and all(checks.values()))), detail)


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


def gate(cases: list[Comparison], tolerance: Decimal = Decimal(0)) -> Verdict:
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
            " created_by, trials, use_cache, tolerance",
            (eval_id,),
        )
        ev = await cur.fetchone()
        if ev is None:
            return
        cur = await conn.execute(
            "SELECT case_id AS id, name, input, expected, recorded_tools FROM eval_suite"
            " WHERE eval_id = %s ORDER BY created_at, case_id",
            (eval_id,),
        )
        cases = await cur.fetchall()
        cur = await conn.execute(
            "SELECT id, content_hash, model FROM agent_versions"
            " WHERE agent_id = %s AND id IN (%s,%s)",
            (ev["agent_id"], ev["candidate_version_id"], ev["baseline_version_id"]),
        )
        versions = {r["id"]: r for r in await cur.fetchall()}

    try:
        scored = []
        for case in cases:
            row = Comparison(case["name"], bool(case["expected"].get("must_not_call")))
            for trial in range(1, ev["trials"] + 1):
                for side, scores in (("candidate", row.candidate), ("baseline", row.baseline)):
                    version_id = ev[f"{side}_version_id"]
                    version = versions[version_id]
                    key = cache_key(
                        case,
                        version["content_hash"],
                        trial,
                        lease.token_budget,
                        _ref(version["model"]),
                    )
                    scores.append(
                        await _score(pool, models, lease, ev, eval_id, version_id, case, trial, key)
                    )
            scored.append(row)
        verdict = gate(scored, ev["tolerance"])
    except (LeaseLost, OperationalError, InterfaceError, PoolTimeout):
        raise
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
        return

    async with fenced(pool, lease) as conn:
        await conn.execute(
            "UPDATE eval_runs SET status = 'done', verdict = %s, reasons = %s, case_count = %s,"
            " candidate_score = %s, baseline_score = %s, finished_at = now() WHERE id = %s",
            (
                verdict.verdict,
                Jsonb(verdict.reasons),
                len(cases),
                verdict.candidate,
                verdict.baseline,
                eval_id,
            ),
        )


def _ref(model: str) -> str:
    try:
        return str(model_ref(model))
    except ValueError:
        return model


def cache_key(
    case: dict[str, Any], content_hash: str, trial: int, token_budget: int, model_ref: str
) -> str:
    """Identity of one trial's evidence. `model_ref` is the resolved provider:model, so
    a legacy name that now resolves elsewhere doesn't reuse old results. The key and
    its scope are deliberately absent: rotating a key keeps the cache."""
    payload = [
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
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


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
    async with fenced(pool, lease) as conn:
        cur = await conn.execute(
            "SELECT score, detail FROM eval_results"
            " WHERE eval_id = %s AND case_id = %s AND version_id = %s AND trial = %s",
            position,
        )
        if done := await cur.fetchone():
            return Score(done["score"], done["detail"])
        # Never replace an interrupted trial with somebody else's cached result.
        cur = await conn.execute(
            "SELECT id FROM runs WHERE eval_id=%s AND eval_case_id=%s"
            " AND version_id=%s AND trial=%s",
            position,
        )
        existing = await cur.fetchone()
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
        if case["expected"].get("must_call") or case["expected"].get("must_not_call"):
            cur = await conn.execute(
                """SELECT
                    ARRAY(SELECT substr(name, 6) FROM spans
                          WHERE run_id = %s AND kind = 'tool' AND status = 'ok') AS completed,
                    ARRAY(SELECT call->>'name' FROM spans,
                          jsonb_array_elements(output->'tool_calls') AS call
                          WHERE run_id = %s AND kind = 'llm' AND status = 'ok') AS requested""",
                (run_id, run_id),
            )
            run.update(await one(cur))
    if run["error_code"] in {
        "model_error",
        "model_unavailable",
        "model_key_missing",
        "model_auth_failed",
        "model_rate_limited",
        "model_not_found",
        "model_bad_request",
        "internal_error",
        "model_timeout",
        "spend_cap",
        "usage_unknown",
    }:
        raise RuntimeError(f"Evaluation interrupted by {run['error_code']}")
    score = score_case(case["expected"], run)
    async with fenced(pool, lease) as conn:
        await conn.execute(
            "INSERT INTO eval_results (eval_id, case_id, version_id, trial, run_id, scorer,"
            " score, detail, cache_key) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (*position, run_id, SCORER, score.value, Jsonb(score.detail), key),
        )
    return score
