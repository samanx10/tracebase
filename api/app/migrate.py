"""Apply SQL migrations from api/migrations in filename order.

    uv run python -m app.migrate

Plain SQL, no ORM: the queue (FOR UPDATE SKIP LOCKED) and the status trigger that
come later are Postgres features first. Each file runs once, in its own
transaction, and is recorded in schema_migrations. An advisory lock makes two
deploys starting at once take turns instead of racing.
"""

import sys
from pathlib import Path
from typing import LiteralString, cast

import psycopg

from app.config import get_settings

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
# Arbitrary constant shared by every migrator of this database.
LOCK_ID = 7_301_884_102


def pending(conn: psycopg.Connection, directory: Path = MIGRATIONS_DIR) -> list[Path]:
    applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
    return [p for p in sorted(directory.glob("*.sql")) if p.stem not in applied]


def migrate(database_url: str, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply every pending migration. Returns the versions applied, in order."""
    applied: list[str] = []
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))
        try:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS schema_migrations (
                       version    text PRIMARY KEY,
                       applied_at timestamptz NOT NULL DEFAULT now()
                   )"""
            )
            for path in pending(conn, directory):
                with conn.transaction():
                    # Repo-owned SQL files, never user input: safe to run as a raw string.
                    conn.execute(cast(LiteralString, path.read_text(encoding="utf-8")))
                    conn.execute(
                        "INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,)
                    )
                applied.append(path.stem)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
    return applied


def main() -> int:
    applied = migrate(get_settings().database_url)
    print("\n".join(f"applied {v}" for v in applied) or "database is up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
