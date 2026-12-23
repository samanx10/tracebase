"""Opt-in run retention: delete old traffic runs, keep the ones evidence depends on.

RUN_RETENTION_DAYS (server-wide) or a project's `run_retention_days` setting turns it
on; unset keeps everything (A16). The project setting wins where both exist.

Deleted: finished traffic runs (not eval trial runs) older than the window, with their
spans, checkpoints, tool executions and approvals (ON DELETE CASCADE).

Kept, however old:
- runs saved as a case (eval_cases.source_run_id): the case's evidence;
- runs an eval scored (eval_results.run_id) and eval trial runs: they belong to
  their eval, which is kept;
- runs still queued, running or waiting for approval.

The sweep runs in small batches so it never holds long locks.
"""

import logging

from app.config import get_settings
from app.db import DbPool

log = logging.getLogger(__name__)

BATCH = 500


async def sweep(pool: DbPool) -> int:
    """Deletes one round of expired runs (all batches). Returns how many."""
    default_days = get_settings().run_retention_days
    total = 0
    while True:
        async with pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                """
                DELETE FROM runs WHERE id IN (
                    SELECT r.id FROM runs r
                    LEFT JOIN project_settings s ON s.project_id = r.project_id
                    WHERE r.eval_id IS NULL
                      AND r.status IN ('succeeded', 'failed', 'cancelled')
                      AND coalesce(s.run_retention_days, %(default)s) IS NOT NULL
                      AND r.created_at < now()
                          - make_interval(days => coalesce(s.run_retention_days, %(default)s))
                      AND NOT EXISTS (SELECT FROM eval_cases c WHERE c.source_run_id = r.id)
                      AND NOT EXISTS (SELECT FROM eval_results e WHERE e.run_id = r.id)
                    ORDER BY r.created_at
                    LIMIT %(batch)s
                    FOR UPDATE OF r SKIP LOCKED
                )
                """,
                {"default": default_days, "batch": BATCH},
            )
            deleted = cur.rowcount
        total += deleted
        if deleted < BATCH:
            break
    if total:
        log.info("retention: deleted %s old runs", total)
    return total
