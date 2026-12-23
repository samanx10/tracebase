"""One async connection pool per process.

Opened by the app's lifespan and handed to request handlers through a dependency,
so tests can point the whole app at a throwaway database.
"""

import secrets
from typing import TYPE_CHECKING, Any, cast

from psycopg import AsyncConnection, AsyncCursor
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

if TYPE_CHECKING:
    from app.config import Settings

# Rows come back as dicts. Typed here once, so every caller (and pyright) knows it.
DbConn = AsyncConnection[DictRow]
DbPool = AsyncConnectionPool[DbConn]


def create_pool(
    database_url: str,
    *,
    min_size: int = 1,
    max_size: int = 10,
    timeout: float = 30.0,
    max_lifetime: float = 3600.0,
    check: bool = False,
    name: str | None = None,
) -> DbPool:
    """`timeout`: how long a caller waits for a connection before PoolTimeout.
    `check`: test a connection before handing it out, so one Postgres dropped (a
    restart, an idle timeout) fails over to a fresh one instead of to the caller."""
    # open=False: the caller opens it inside a running event loop (the app lifespan).
    return AsyncConnectionPool(
        database_url,
        connection_class=DbConn,
        min_size=min_size,
        max_size=max_size,
        timeout=timeout,
        max_lifetime=max_lifetime,
        check=cast(Any, AsyncConnectionPool.check_connection) if check else None,
        name=name,
        open=False,
        kwargs={"row_factory": dict_row},
    )


def worker_pool(database_url: str, settings: "Settings") -> DbPool:
    """The worker's own pool: room for each job's trials plus its heartbeat, a short
    wait so a starved heartbeat fails fast (the lease is at least 3x this), checked
    connections, and recycled ones."""
    per_job = settings.eval_concurrency + 2
    return create_pool(
        database_url,
        max_size=settings.worker_concurrency * per_job + 4,
        timeout=settings.worker_pool_timeout_seconds,
        max_lifetime=settings.worker_pool_max_lifetime_seconds,
        check=True,
        name="worker",
    )


async def one(cur: AsyncCursor[DictRow]) -> DictRow:
    """The single row a query is guaranteed to return (INSERT ... RETURNING, count(*), a
    row we just locked). Raises instead of handing back None if that guarantee breaks."""
    row = await cur.fetchone()
    if row is None:
        raise LookupError("query returned no row")
    return row


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"
