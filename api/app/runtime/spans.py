"""Writes a run's spans as they start and finish.

Each span is inserted as `running` when it starts and updated when it ends, so a
crash leaves an honest record of where the run stopped. Times come from the database
clock, so a run resumed by another worker keeps one consistent timeline. Day 5
replaces explicit parent ids with a contextvar-based `span()`; the table doesn't change.
"""

import secrets
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from app.db import DbPool, one


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


@dataclass
class SpanWriter:
    pool: DbPool
    run_id: str
    _seq: int = 0

    @classmethod
    async def resume(cls, pool: DbPool, run_id: str) -> "SpanWriter":
        """A writer that continues the run's sequence, wherever an earlier attempt left it."""
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT coalesce(max(seq) + 1, 0) AS next FROM spans WHERE run_id = %s",
                (run_id,),
            )
            return cls(pool, run_id, (await one(cur))["next"])

    async def start(
        self, *, kind: str, name: str, parent_id: str | None = None, input: Any = None
    ) -> str:
        span_id = new_id("spn")
        seq = self._seq
        self._seq += 1
        async with self.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO spans"
                " (id, run_id, parent_id, seq, kind, name, status, started_at, input)"
                " VALUES (%s, %s, %s, %s, %s, %s, 'running', clock_timestamp(), %s)",
                (span_id, self.run_id, parent_id, seq, kind, name, _json(input)),
            )
        return span_id

    async def finish(
        self,
        span_id: str,
        *,
        status: str = "ok",
        output: Any = None,
        attrs: dict[str, Any] | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        cost_usd: Decimal | None = None,
    ) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE spans s SET status = %s, ended_at = t.now,"
                " duration_ms = greatest(0, round(extract(epoch FROM t.now - s.started_at)"
                "  * 1000))::int,"
                " output = %s, attrs = s.attrs || %s, input_tokens = %s, output_tokens = %s,"
                " cost_usd = %s"
                " FROM (SELECT clock_timestamp() AS now) t WHERE s.id = %s",
                (
                    status,
                    _json(output),
                    Jsonb(attrs or {}),
                    input_tokens,
                    output_tokens,
                    cost_usd,
                    span_id,
                ),
            )

    async def abandon_open(self, *, keep: str | None = None) -> int:
        """Closes spans a dead worker left `running` (except `keep`, the run's root)."""
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "UPDATE spans s SET status = 'error', ended_at = t.now,"
                " duration_ms = greatest(0, round(extract(epoch FROM t.now - s.started_at)"
                "  * 1000))::int,"
                ' attrs = s.attrs || \'{"error": "worker_lost"}\'::jsonb'
                " FROM (SELECT clock_timestamp() AS now) t"
                " WHERE s.run_id = %s AND s.status = 'running' AND s.id IS DISTINCT FROM %s",
                (self.run_id, keep),
            )
            return cur.rowcount


def _json(value: Any) -> Jsonb | None:
    return None if value is None else Jsonb(value)
