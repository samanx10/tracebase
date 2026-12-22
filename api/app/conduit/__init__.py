"""Conduit as a tool source: tools a project's Conduit agent is granted, called over MCP.

Names. A version lists a Conduit tool as `conduit.<tool>` (readable, part of the
version's identity). Models see `conduit__<tool>`: Anthropic and OpenAI reject dots
in tool names. Tool executions and replay records use the model-facing name.

Approval happens in Conduit only. A held call parks the run (app/conduit/holds.py)
and Tracebase polls Conduit until a person there decides.
"""

import re
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidTag

from app.conduit.client import ConduitClient, ConduitUnavailable, Connection
from app.db import DbConn, DbPool
from app.keys import SecretBox

VERSION_PREFIX = "conduit."
MODEL_PREFIX = "conduit__"
# Conduit's own tools: Tracebase uses them itself and never offers them to a model.
SYSTEM_TOOLS = frozenset({"get_call_status"})
VERSION_TOOL = re.compile(r"^conduit\.[a-z][a-z0-9_]{0,62}$")


def is_conduit(version_tool: str) -> bool:
    return version_tool.startswith(VERSION_PREFIX)


def remote_name(name: str) -> str:
    """`conduit.x` or `conduit__x` -> `x`."""
    for prefix in (VERSION_PREFIX, MODEL_PREFIX):
        if name.startswith(prefix):
            return name[len(prefix) :]
    raise ValueError(f"not a Conduit tool: {name}")


def model_name(version_tool: str) -> str:
    return MODEL_PREFIX + remote_name(version_tool)


def aad(project: str) -> str:
    return f"{project}|conduit|connection"


SUMMARY = "url, web_url, client_id, last4, updated_by, updated_at"


def summary(row: dict[str, Any], user: str) -> dict[str, Any]:
    """What the API may show: never the secret."""
    return {
        "connected": True,
        "url": row["url"],
        "web_url": row["web_url"],
        "client_id": row["client_id"],
        "secret_last4": row["last4"],
        "set_by_you": row["updated_by"] == user,
        "updated_at": row["updated_at"],
    }


@dataclass
class ConduitHub:
    """Sealed per-project connections plus one shared HTTP client and token cache."""

    box: SecretBox
    client: ConduitClient

    async def get(self, conn: DbConn, project: str) -> Connection | None:
        cur = await conn.execute(
            "SELECT url, web_url, client_id, sealed_secret, updated_at FROM conduit_connections"
            " WHERE project_id = %s",
            (project,),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        try:
            secret = self.box.open(bytes(row["sealed_secret"]), aad(project))
        except InvalidTag:
            raise ConduitUnavailable(
                "conduit_secret_unreadable",
                "The stored Conduit secret can't be decrypted (the server's secrets key"
                " changed). Connect Conduit again in Settings.",
            ) from None
        return Connection(
            project=project,
            url=row["url"],
            client_id=row["client_id"],
            client_secret=secret,
            web_url=row["web_url"],
            version=row["updated_at"].isoformat(),
        )

    async def connection(self, pool: DbPool, project: str) -> Connection | None:
        async with pool.connection() as conn:
            return await self.get(conn, project)

    async def put(
        self,
        conn: DbConn,
        *,
        project: str,
        user: str,
        url: str,
        web_url: str | None,
        client_id: str,
        client_secret: str,
    ) -> dict[str, Any]:
        sealed = self.box.seal(client_secret, aad(project))
        cur = await conn.execute(
            "INSERT INTO conduit_connections (project_id, url, web_url, client_id,"
            " sealed_secret, last4, created_by, updated_by)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT (project_id) DO UPDATE SET url = EXCLUDED.url,"
            " web_url = EXCLUDED.web_url, client_id = EXCLUDED.client_id,"
            " sealed_secret = EXCLUDED.sealed_secret, last4 = EXCLUDED.last4,"
            " updated_by = EXCLUDED.updated_by, updated_at = clock_timestamp()"
            f" RETURNING {SUMMARY}",
            (project, url, web_url, client_id, sealed, client_secret[-4:], user, user),
        )
        row = await cur.fetchone()
        assert row is not None
        return summary(row, user)

    async def describe(self, conn: DbConn, project: str, user: str) -> dict[str, Any]:
        cur = await conn.execute(
            f"SELECT {SUMMARY} FROM conduit_connections WHERE project_id = %s", (project,)
        )
        row = await cur.fetchone()
        return summary(row, user) if row else {"connected": False}

    async def delete(self, conn: DbConn, project: str) -> bool:
        cur = await conn.execute(
            "DELETE FROM conduit_connections WHERE project_id = %s", (project,)
        )
        return cur.rowcount > 0

    async def offered_tools(self, connection: Connection) -> list[dict[str, Any]]:
        """Granted tools a version may list, as `conduit.<tool>`."""
        tools = await self.client.list_tools(connection)
        return [
            {**t, "name": VERSION_PREFIX + t["name"], "remote_name": t["name"]}
            for t in tools
            if t["name"] not in SYSTEM_TOOLS
        ]


async def web_url(pool: DbPool, project: str) -> str | None:
    """The project's Conduit web origin, for links. No secrets needed."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT web_url FROM conduit_connections WHERE project_id = %s", (project,)
        )
        row = await cur.fetchone()
    return row["web_url"] if row else None


__all__ = [
    "ConduitClient",
    "ConduitHub",
    "ConduitUnavailable",
    "Connection",
    "is_conduit",
    "model_name",
    "remote_name",
]
