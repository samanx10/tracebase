"""Run every case on a candidate version and on the baseline, score, and gate.

STUB (Day 3, F8 and F9):
- one scorer, `category_match`;
- one trial per case, and the baseline is re-run every time (no cache by content hash);
- the gate passes when the candidate's mean is at least the baseline's mean;
- it runs in-process after the request, like runs do (Day 4 moves both to the queue).

Day 6 adds must_call / must_not_call / schema_valid, 3 trials, caching, and gate v1
("no case that reliably passed now reliably fails"). `score_case` and `gate` keep
their shapes, so the API and UI don't change.
"""

import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from app.db import DbPool, one
from app.runtime.agent import execute_run
from app.runtime.model import ModelRouter
from app.runtime.spans import new_id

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
        return Score(Decimal(0), {"expected": want, "got": None, "run_status": run["status"]})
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
    if cand < base:
        reasons.insert(0, f"Candidate mean {cand:.2f} is below the live version's {base:.2f}")
        return Verdict("fail", cand, base, reasons)
    reasons.insert(0, f"Candidate mean {cand:.2f} is at least the live version's {base:.2f}")
    return Verdict("pass", cand, base, reasons)


async def execute_eval(pool: DbPool, models: ModelRouter, eval_id: str) -> None:
    async with pool.connection() as conn:
        # Claim: a double trigger runs the eval once.
        cur = await conn.execute(
            "UPDATE eval_runs SET status = 'running' WHERE id = %s AND status = 'queued'"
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
                run = await _run_case(pool, models, ev, eval_id, version_id, case)
                score = score_case(case["expected"], run)
                await _save_result(pool, eval_id, case["id"], version_id, run["id"], score)
                row[side] = score
            scored.append(row)
        verdict = gate(scored)
    except Exception as exc:
        log.exception("eval %s crashed", eval_id)
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE eval_runs SET status = 'error', error_message = %s, finished_at = now()"
                " WHERE id = %s",
                (f"{type(exc).__name__}: {exc}"[:500], eval_id),
            )
        return

    async with pool.connection() as conn:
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


async def _run_case(
    pool: DbPool,
    models: ModelRouter,
    ev: dict[str, Any],
    eval_id: str,
    version_id: str,
    case: dict[str, Any],
) -> dict[str, Any]:
    run_id = new_id("run")
    async with pool.connection() as conn:
        await conn.execute(
            "INSERT INTO runs (id, project_id, agent_id, version_id, input, created_by, eval_id)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (
                run_id,
                ev["project_id"],
                ev["agent_id"],
                version_id,
                Jsonb(case["input"]),
                ev["created_by"],
                eval_id,
            ),
        )
    await execute_run(pool, models, run_id)
    async with pool.connection() as conn:
        cur = await conn.execute("SELECT id, status, output FROM runs WHERE id = %s", (run_id,))
        return await one(cur)


async def _save_result(
    pool: DbPool,
    eval_id: str,
    case_id: str,
    version_id: str,
    run_id: str,
    score: Score,
) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "INSERT INTO eval_results (eval_id, case_id, version_id, run_id, scorer, score,"
            " detail) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (eval_id, case_id, version_id, run_id, SCORER, score.value, Jsonb(score.detail)),
        )
