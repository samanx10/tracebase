"""Writes a run's spans as they start and finish.

Each span is inserted as `running` when it starts and updated when it ends, so a
crash leaves an honest record of where the run stopped. Times come from the database
clock, so a run resumed by another worker keeps one consistent timeline.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from app.db import DbPool, new_id, one
from app.queue import Lease, LeaseLost, fenced


@dataclass
class Span:
    id: str
    status: str = "ok"
    output: Any = None
    attrs: dict[str, Any] = field(default_factory=dict)
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: Decimal | None = None


_current: ContextVar[tuple["SpanWriter", str] | None] = ContextVar("current_span", default=None)


@dataclass
class SpanWriter:
    pool: DbPool
    run_id: str
    lease: Lease
    root_id: str | None
    _seq: int

    @classmethod
    async def resume(
        cls, pool: DbPool, run_id: str, lease: Lease, root_id: str | None
    ) -> "SpanWriter":
        """A writer that continues the run's sequence, wherever an earlier attempt left it."""
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT coalesce(max(seq) + 1, 0) AS next FROM spans WHERE run_id = %s",
                (run_id,),
            )
            return cls(pool, run_id, lease, root_id, (await one(cur))["next"])

    @asynccontextmanager
    async def span(self, *, kind: str, name: str, input: Any = None) -> AsyncIterator[Span]:
        span = Span(await self.start(kind=kind, name=name, input=input))
        token = _current.set((self, span.id))
        try:
            yield span
        except LeaseLost:
            raise
        except Exception as exc:
            await self.finish(
                span.id, status="error", attrs={**span.attrs, "error": type(exc).__name__}
            )
            raise
        else:
            await self.finish(
                span.id,
                status=span.status,
                output=span.output,
                attrs=span.attrs,
                input_tokens=span.input_tokens,
                output_tokens=span.output_tokens,
                cost_usd=span.cost_usd,
            )
        finally:
            _current.reset(token)

    async def start(self, *, kind: str, name: str, input: Any = None) -> str:
        current = _current.get()
        parent_id = current[1] if current and current[0] is self else self.root_id
        span_id = new_id("spn")
        seq = self._seq
        self._seq += 1
        async with fenced(self.pool, self.lease) as conn:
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
        async with fenced(self.pool, self.lease) as conn:
            await conn.execute(
                "UPDATE spans s SET status = %s, ended_at = t.now,"
                " duration_ms = greatest(0, round(extract(epoch FROM t.now - s.started_at)"
                "  * 1000))::bigint,"
                " output = %s, attrs = s.attrs || %s, input_tokens = %s, output_tokens = %s,"
                " cost_usd = %s"
                " FROM (SELECT clock_timestamp() AS now) t WHERE s.id = %s AND s.run_id = %s",
                (
                    status,
                    _json(output),
                    Jsonb(attrs or {}),
                    input_tokens,
                    output_tokens,
                    cost_usd,
                    span_id,
                    self.run_id,
                ),
            )

    async def abandon_open(self, *, keep: str | None = None) -> int:
        """Closes spans a dead worker left `running` (except `keep`, the run's root)."""
        async with fenced(self.pool, self.lease) as conn:
            cur = await conn.execute(
                "UPDATE spans s SET status = 'error', ended_at = t.now,"
                " duration_ms = greatest(0, round(extract(epoch FROM t.now - s.started_at)"
                "  * 1000))::bigint,"
                ' attrs = s.attrs || \'{"error": "worker_lost"}\'::jsonb'
                " FROM (SELECT clock_timestamp() AS now) t"
                " WHERE s.run_id = %s AND s.status = 'running' AND s.id IS DISTINCT FROM %s",
                (self.run_id, keep),
            )
            return cur.rowcount


def _json(value: Any) -> Jsonb | None:
    return None if value is None else Jsonb(value)
