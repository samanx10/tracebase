"""One Postgres listener per API process. Slow subscribers coalesce changes."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import suppress
from typing import LiteralString

import psycopg
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.db import DbPool
from app.deps import CurrentScope, Pool
from app.release import EvalId
from app.runs import RunId

router = APIRouter(tags=["progress"])
log = logging.getLogger(__name__)


class Progress:
    def __init__(self) -> None:
        self.waiters: dict[str, set[asyncio.Event]] = {}
        self.ready = asyncio.Event()
        self.closed = False

    def close(self) -> None:
        self.closed = True
        for listeners in self.waiters.values():
            for changed in listeners:
                changed.set()

    async def listen(self, url: str) -> None:
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(url, autocommit=True) as conn:
                    await conn.execute("LISTEN tracebase_progress")
                    self.ready.set()
                    async for message in conn.notifies():
                        for event in self.waiters.get(message.payload, ()):
                            event.set()
            except psycopg.Error:
                log.exception("Progress listener disconnected")
                await asyncio.sleep(1)
            finally:
                self.ready.clear()


RUN = """
SELECT r.status, count(s.id) AS spans, count(s.ended_at) AS finished
FROM runs r LEFT JOIN spans s ON s.run_id = r.id
WHERE r.project_id = %s AND r.id = %s GROUP BY r.id
"""
EVAL = """
SELECT e.status, count(s.case_id) AS scored
FROM eval_runs e LEFT JOIN eval_results s ON s.eval_id = e.id
WHERE e.project_id = %s AND e.id = %s GROUP BY e.id
"""


async def stream(
    progress: Progress, pool: DbPool, project: str, key: str, query: LiteralString
) -> StreamingResponse:
    async def read():
        async with pool.connection() as conn:
            cur = await conn.execute(query, (project, key))
            return await cur.fetchone()

    if not await read():
        raise HTTPException(404, "Not found")

    async def events() -> AsyncIterator[str]:
        changed = asyncio.Event()
        listeners = progress.waiters.setdefault(key, set())
        listeners.add(changed)
        previous = None
        try:
            while not progress.closed:
                changed.clear()
                # Subscribe before the snapshot so updates cannot fall in the gap.
                state = await read()
                done = not state or state["status"] not in ("queued", "running", "waiting_approval")
                if done or state != previous:
                    name = "done" if done else "progress"
                    yield f"event: {name}\ndata: {json.dumps(state)}\n\n"
                    if done:
                        return
                    previous = state
                else:
                    yield ": keepalive\n\n"
                # Reconcile even if a notification was missed during reconnect.
                with suppress(TimeoutError):
                    await asyncio.wait_for(changed.wait(), 10 if progress.ready.is_set() else 1)
        finally:
            listeners.remove(changed)
            if not listeners:
                del progress.waiters[key]

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "private, no-store, no-transform", "X-Accel-Buffering": "no"},
    )


@router.get("/runs/{run_id}/events")
async def run_events(run_id: RunId, request: Request, scope: CurrentScope, pool: Pool):
    return await stream(request.app.state.progress, pool, scope.project, run_id, RUN)


@router.get("/evals/{eval_id}/events")
async def eval_events(eval_id: EvalId, request: Request, scope: CurrentScope, pool: Pool):
    return await stream(request.app.state.progress, pool, scope.project, eval_id, EVAL)
