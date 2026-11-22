"""One async connection pool per process.

Opened by the app's lifespan and handed to request handlers through a dependency,
so tests can point the whole app at a throwaway database.
"""

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


def create_pool(database_url: str, *, min_size: int = 1, max_size: int = 10) -> AsyncConnectionPool:
    # open=False: the caller opens it inside a running event loop (the app lifespan).
    return AsyncConnectionPool(
        database_url,
        min_size=min_size,
        max_size=max_size,
        open=False,
        # Rows come back as dicts, so handlers serialize them without positional indexing.
        kwargs={"row_factory": dict_row},
    )
