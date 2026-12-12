"""Tool calls recorded by their place in the run, so a resumed run never repeats one.

The key is (run, step, call index): where the call sits in the run's plan, the same
whichever worker or attempt is asking. `begin` is written before the tool runs and
`finish` after, which leaves three cases on resume:

- done: the result is replayed; the tool is not called again;
- never begun: the tool runs normally;
- begun, not done: the worker died while the tool was running, and whether its effect
  happened is unknown. A low-risk tool is run again (reads are safe to repeat). A
  high-risk one is not: the model is told the outcome is unknown. At-most-once beats
  resetting a password twice.
"""

from dataclasses import dataclass
from typing import Any, Literal

from psycopg.types.json import Jsonb

from app.db import DbPool
from app.queue import Lease, fenced
from app.runtime.model import ToolCall


@dataclass(frozen=True)
class Prior:
    state: Literal["new", "done", "unknown"]
    result: dict[str, Any] | None = None
    ok: bool = True


async def begin(
    pool: DbPool, lease: Lease, run_id: str, step: int, index: int, call: ToolCall
) -> Prior:
    async with fenced(pool, lease) as conn:
        cur = await conn.execute(
            "INSERT INTO tool_executions (run_id, step, call_index, tool, args, status)"
            " VALUES (%s, %s, %s, %s, %s, 'started')"
            " ON CONFLICT (run_id, step, call_index) DO UPDATE"
            "  SET attempts = tool_executions.attempts + 1"
            "  WHERE tool_executions.status = 'started'"
            " RETURNING (xmax = 0) AS inserted",
            (run_id, step, index, call.name, Jsonb(call.args)),
        )
        row = await cur.fetchone()
        if row is not None:
            # Inserted now, or found `started` (and its attempt counted).
            return Prior("new" if row["inserted"] else "unknown")
        cur = await conn.execute(
            "SELECT result, ok FROM tool_executions"
            " WHERE run_id = %s AND step = %s AND call_index = %s",
            (run_id, step, index),
        )
        done = await cur.fetchone()
        assert done is not None  # the conflict above means the row exists
        return Prior("done", done["result"], done["ok"])


async def finish(
    pool: DbPool,
    lease: Lease,
    run_id: str,
    step: int,
    index: int,
    result: dict[str, Any],
    ok: bool,
) -> None:
    async with fenced(pool, lease) as conn:
        await conn.execute(
            "UPDATE tool_executions SET status = 'done', result = %s, ok = %s,"
            " finished_at = now() WHERE run_id = %s AND step = %s AND call_index = %s",
            (Jsonb(result), ok, run_id, step, index),
        )
