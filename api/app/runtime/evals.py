"""Run every case on a candidate version and on the baseline, score, and gate.

STUB (Day 3, F8 and F9):
- one scorer, `category_match`;
- one trial per case, and the baseline is re-run every time (no cache by content hash);
- the gate passes when the candidate's mean is at least the baseline's mean.

Day 6 adds must_call / must_not_call / schema_valid, 3 trials, caching, and gate v1
("no case that reliably passed now reliably fails"). `score_case` and `gate` keep
their shapes, so the API and UI don't change.

Durable: an eval is one job on the queue, and its case runs execute under that job's
lease. If the worker dies, the next one resumes: scored cases keep their results, a
half-finished case run resumes from its checkpoint, and nothing is run twice.
"""

import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from app.db import DbPool, new_id, one
from app.queue import Lease, LeaseLost, fenced
from app.runtime.agent import execute_run
from app.runtime.model import ModelRouter

log = logging.getLogger(__name__)

SCORER = "category_match"
# A Decimal with 4 places, matching numeric(5, 4).
_Q = Decimal("0.0001")


@dataclass(frozen=True)
class Score:
    value: Decimal
    detail: dict[str, Any]


def score_case(expected: dict[str, Any], run: dict[str, Any]) -> Score:
    """1 if the run succeeded with the expected category, else 0. A failed run scores 0."""
    want = expected.get("category")
    if run["status"] != "succeeded":
        return Score(
            Decimal(0),
            {
                "expected": want,
                "got": None,
                "run_status": run["status"],
                "error_code": run.get("error_code"),
            },
        )
    got = (run["output"] or {}).get("category")
    return Score(Decimal(int(got == want)), {"expected": want, "got": got})


@dataclass
class Verdict:
    verdict: str  # pass | fail
    candidate: Decimal
    baseline: Decimal
    reasons: list[str] = field(default_factory=list)


def mean(scores: list[Decimal]) -> Decimal:
    return (sum(scores, Decimal(0)) / len(scores)).quantize(_Q) if scores else Decimal(0)


def gate(cases: list[dict[str, Any]]) -> Verdict:
    """cases: [{"name", "candidate": Score, "baseline": Score}]. Mean vs mean (stub)."""
    cand = mean([c["candidate"].value for c in cases])
    base = mean([c["baseline"].value for c in cases])
    # Reasons, worst first: what broke, then the totals that decided it.
    regressed = [c["name"] for c in cases if c["candidate"].value < c["baseline"].value]
    improved = [c["name"] for c in cases if c["candidate"].value > c["baseline"].value]
    reasons = [f"Regressed: {name}" for name in regressed]
    reasons += [f"Improved: {name}" for name in improved]
    mismatches = [
        f"Tool replay mismatch on {side}: {case['name']}"
        for case in cases
        for side in ("candidate", "baseline")
        if case[side].detail.get("error_code") == "replay_mismatch"
    ]
    if mismatches:
        return Verdict("fail", cand, base, mismatches + reasons)
    if cand < base:
        reasons.insert(0, f"Candidate mean {cand:.2f} is below the live version's {base:.2f}")
        return Verdict("fail", cand, base, reasons)
    reasons.insert(0, f"Candidate mean {cand:.2f} is at least the live version's {base:.2f}")
    return Verdict("pass", cand, base, reasons)


async def execute_eval(pool: DbPool, models: ModelRouter, eval_id: str, lease: Lease) -> None:
    """Runs, or resumes, one eval. A no-op for an eval that already finished."""
    async with fenced(pool, lease) as conn:
        cur = await conn.execute(
            "UPDATE eval_runs SET status = 'running' WHERE id = %s"
            " AND status IN ('queued', 'running')"
            " RETURNING project_id, agent_id, candidate_version_id, baseline_version_id,"
            " created_by",
            (eval_id,),
        )
        ev = await cur.fetchone()
        if ev is None:
            return
        cur = await conn.execute(
            "SELECT id, name, input, expected FROM eval_cases WHERE agent_id = %s"
            " ORDER BY created_at, id",
            (ev["agent_id"],),
        )
        cases = await cur.fetchall()

    try:
        scored = []
        for case in cases:
            row = {"name": case["name"]}
            for side in ("candidate", "baseline"):
                version_id = ev[f"{side}_version_id"]
                row[side] = await _score(pool, models, lease, ev, eval_id, version_id, case)
            scored.append(row)
        verdict = gate(scored)
    except LeaseLost:
        raise
    except Exception as exc:
        log.exception("eval %s crashed", eval_id)
        async with fenced(pool, lease) as conn:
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


async def _score(
    pool: DbPool,
    models: ModelRouter,
    lease: Lease,
    ev: dict[str, Any],
    eval_id: str,
    version_id: str,
    case: dict[str, Any],
) -> Score:
    """The case's score on one version: recorded if an earlier attempt got that far."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT score, detail FROM eval_results"
            " WHERE eval_id = %s AND case_id = %s AND version_id = %s",
            (eval_id, case["id"], version_id),
        )
        done = await cur.fetchone()
    if done is not None:
        return Score(done["score"], done["detail"])

    run_id = await _case_run(pool, lease, ev, eval_id, version_id, case)
    await execute_run(pool, models, run_id, lease)
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT status, output, error_code FROM runs WHERE id = %s", (run_id,)
        )
        run = await one(cur)
    if run["error_code"] == "budget_exceeded":
        raise RuntimeError("Evaluation stopped because a run exceeded its budget")
    if run["error_code"] in {"model_error", "model_unavailable", "internal_error"}:
        raise RuntimeError(f"Evaluation interrupted by {run['error_code']}")
    score = score_case(case["expected"], run)
    async with fenced(pool, lease) as conn:
        await conn.execute(
            "INSERT INTO eval_results (eval_id, case_id, version_id, run_id, scorer, score,"
            " detail) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (eval_id, case["id"], version_id, run_id, SCORER, score.value, Jsonb(score.detail)),
        )
    return score


async def _case_run(
    pool: DbPool,
    lease: Lease,
    ev: dict[str, Any],
    eval_id: str,
    version_id: str,
    case: dict[str, Any],
) -> str:
    """The run for this case on this version: the one an earlier attempt made, or a new one."""
    async with fenced(pool, lease) as conn:
        await conn.execute(
            "INSERT INTO runs (id, project_id, agent_id, version_id, input, created_by,"
            " eval_id, eval_case_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT (eval_id, eval_case_id, version_id) DO NOTHING",
            (
                new_id("run"),
                ev["project_id"],
                ev["agent_id"],
                version_id,
                Jsonb(case["input"]),
                ev["created_by"],
                eval_id,
                case["id"],
            ),
        )
        cur = await conn.execute(
            "SELECT id FROM runs WHERE eval_id = %s AND eval_case_id = %s AND version_id = %s",
            (eval_id, case["id"], version_id),
        )
        return (await one(cur))["id"]
