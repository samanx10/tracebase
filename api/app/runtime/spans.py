"""Writes a run's spans as they start and finish.

Each span is inserted as `running` when it starts and updated when it ends, so a
crash leaves an honest record of where the run stopped. Day 5 replaces explicit
parent ids with a contextvar-based `span()`; the table doesn't change.
"""

import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


@dataclass
class _Open:
    started: float


@dataclass
class SpanWriter:
    pool: AsyncConnectionPool
    run_id: str
    _seq: int = 0
    _open: dict[str, _Open] = field(default_factory=dict)

    async def start(
        self, *, kind: str, name: str, parent_id: str | None = None, input: Any = None
    ) -> str:
        span_id = new_id("spn")
        seq = self._seq
        self._seq += 1
        self._open[span_id] = _Open(time.perf_counter())
        async with self.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO spans"
                " (id, run_id, parent_id, seq, kind, name, status, started_at, input)"
                " VALUES (%s, %s, %s, %s, %s, %s, 'running', %s, %s)",
                (span_id, self.run_id, parent_id, seq, kind, name, datetime.now(UTC), _json(input)),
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
    ) -> int:
        opened = self._open.pop(span_id)
        duration_ms = round((time.perf_counter() - opened.started) * 1000)
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE spans SET status = %s, ended_at = %s, duration_ms = %s, output = %s,"
                " attrs = %s, input_tokens = %s, output_tokens = %s, cost_usd = %s"
                " WHERE id = %s",
                (
                    status,
                    datetime.now(UTC),
                    duration_ms,
                    _json(output),
                    Jsonb(attrs or {}),
                    input_tokens,
                    output_tokens,
                    cost_usd,
                    span_id,
                ),
            )
        return duration_ms


def _json(value: Any) -> Jsonb | None:
    return None if value is None else Jsonb(value)
