"""One async connection pool per process.

Opened by the app's lifespan and handed to request handlers through a dependency,
so tests can point the whole app at a throwaway database.
"""

import secrets

from psycopg import AsyncConnection, AsyncCursor
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

# Rows come back as dicts. Typed here once, so every caller (and pyright) knows it.
DbConn = AsyncConnection[DictRow]
DbPool = AsyncConnectionPool[DbConn]


def create_pool(database_url: str, *, min_size: int = 1, max_size: int = 10) -> DbPool:
    # open=False: the caller opens it inside a running event loop (the app lifespan).
    return AsyncConnectionPool(
        database_url,
        connection_class=DbConn,
        min_size=min_size,
        max_size=max_size,
        open=False,
        kwargs={"row_factory": dict_row},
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
