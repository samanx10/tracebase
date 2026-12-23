"""Conduit as a tool source: tools a project's Conduit agent is granted, called over MCP.

Names. A version lists a Conduit tool as `conduit.<tool>` (readable, part of the
version's identity). Models see `conduit__<tool>`: Anthropic and OpenAI reject dots
in tool names. Tool executions and replay records use the model-facing name.

Identities. A workspace has one Conduit connection (a Conduit agent is a service
identity, not a person). A Tracebase agent may have its own instead, so each agent
can be granted only what it needs: lookups try the agent's row first, then the
workspace's (`agent_id IS NULL`).

Health. Each connection remembers when it was last checked, when it last worked and
the last error, so Settings can say "credentials rejected 3 min ago" instead of a
green "Connected" after the Conduit agent was revoked. Test and Save update it, and
so do calls that runs make when Conduit refuses the credentials.

Approval happens in Conduit only. A held call parks the run (app/conduit/holds.py)
and Tracebase polls Conduit until a person there decides.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, LiteralString

from cryptography.exceptions import InvalidTag

from app.conduit.client import CallMeta, ConduitClient, ConduitUnavailable, Connection
from app.config import get_settings
from app.db import DbConn, DbPool
from app.keys import SecretBox

VERSION_PREFIX = "conduit."
MODEL_PREFIX = "conduit__"
# Conduit's own tools: Tracebase uses them itself and never offers them to a model.
SYSTEM_TOOLS = frozenset({"get_call_status", "withdraw_call"})
VERSION_TOOL = re.compile(r"^conduit\.[a-z][a-z0-9_]{0,62}$")
# Errors a run's call says something about the connection itself (not about Conduit
# being busy for a moment): they turn the Settings health line red.
HEALTH_CODES = frozenset(
    {"conduit_auth_failed", "conduit_not_gateway", "conduit_protocol", "conduit_blocked"}
)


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


def spec_hash(tool_specs: dict[str, Any] | None) -> str | None:
    """Identity of the Conduit tool specs a version froze (TPR-07). None when it has
    none, so versions without Conduit tools keep the hash they always had."""
    if not tool_specs:
        return None
    canonical = json.dumps(tool_specs, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def aad(project: str, agent_id: str | None = None) -> str:
    if agent_id is None:
        return f"{project}|conduit|connection"
    return f"{project}|{agent_id}|conduit|connection"


SUMMARY = (
    "url, web_url, client_id, last4, updated_by, updated_at, agent_id,"
    " last_checked_at, last_ok_at, last_error_code, last_error"
)


def health(row: dict[str, Any]) -> dict[str, Any]:
    """ok: the last check worked. failing: it didn't (error says why). unchecked: never tried."""
    if row.get("last_error_code"):
        state = "failing"
    elif row.get("last_ok_at"):
        state = "ok"
    else:
        state = "unchecked"
    error = (
        {"code": row["last_error_code"], "message": row["last_error"]}
        if row.get("last_error_code")
        else None
    )
    return {
        "state": state,
        "checked_at": row.get("last_checked_at"),
        "ok_at": row.get("last_ok_at"),
        "error": error,
    }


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
        "agent_id": row.get("agent_id"),
        "health": health(row),
    }


def _scope_sql(agent_id: str | None) -> tuple[LiteralString, tuple[Any, ...]]:
    """WHERE fragment for exactly one connection row (workspace or one agent's)."""
    if agent_id is None:
        return "project_id = %s AND agent_id IS NULL", ()
    return "project_id = %s AND agent_id = %s", (agent_id,)


@dataclass
class ConduitHub:
    """Sealed per-project connections plus one shared HTTP client and token cache."""

    box: SecretBox
    client: ConduitClient

    async def get(
        self, conn: DbConn, project: str, agent_id: str | None = None, *, exact: bool = False
    ) -> Connection | None:
        """The connection a call by `agent_id` uses: its own, else the workspace's.
        `exact`: only the row for that scope (managing one agent's override)."""
        if exact or agent_id is None:
            where, extra = _scope_sql(agent_id)
            cur = await conn.execute(
                "SELECT url, web_url, client_id, sealed_secret, updated_at, agent_id,"
                f" last_error_code FROM conduit_connections WHERE {where}",
                (project, *extra),
            )
        else:
            cur = await conn.execute(
                "SELECT url, web_url, client_id, sealed_secret, updated_at, agent_id,"
                " last_error_code FROM conduit_connections"
                " WHERE project_id = %s AND (agent_id = %s OR agent_id IS NULL)"
                " ORDER BY agent_id IS NULL LIMIT 1",
                (project, agent_id),
            )
        row = await cur.fetchone()
        if row is None:
            return None
        try:
            secret = self.box.open(bytes(row["sealed_secret"]), aad(project, row["agent_id"]))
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
            agent_id=row["agent_id"],
            unhealthy=row["last_error_code"] is not None,
        )

    async def connection(
        self, pool: DbPool, project: str, agent_id: str | None = None
    ) -> Connection | None:
        async with pool.connection() as conn:
            return await self.get(conn, project, agent_id)

    async def put(
        self,
        conn: DbConn,
        *,
        project: str,
        user: str,
        url: str,
        web_url: str | None,
        client_id: str,
        client_secret: str | None,
        agent_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Creates or replaces a connection. Without a secret, the stored one is kept
        (None if there is none to keep). New credentials start unchecked."""
        if client_secret is None:
            where, extra = _scope_sql(agent_id)
            cur = await conn.execute(
                "UPDATE conduit_connections SET url = %s, web_url = %s, client_id = %s,"
                " updated_by = %s, updated_at = clock_timestamp(), last_checked_at = NULL,"
                " last_ok_at = NULL, last_error_code = NULL, last_error = NULL"
                f" WHERE {where} RETURNING {SUMMARY}",
                (url, web_url, client_id, user, project, *extra),
            )
            row = await cur.fetchone()
            return summary(row, user) if row else None
        sealed = self.box.seal(client_secret, aad(project, agent_id))
        cur = await conn.execute(
            "INSERT INTO conduit_connections (project_id, agent_id, url, web_url, client_id,"
            " sealed_secret, last4, created_by, updated_by)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT ON CONSTRAINT conduit_connections_scope_key DO UPDATE SET"
            " url = EXCLUDED.url, web_url = EXCLUDED.web_url, client_id = EXCLUDED.client_id,"
            " sealed_secret = EXCLUDED.sealed_secret, last4 = EXCLUDED.last4,"
            " updated_by = EXCLUDED.updated_by, updated_at = clock_timestamp(),"
            " last_checked_at = NULL, last_ok_at = NULL, last_error_code = NULL,"
            " last_error = NULL"
            f" RETURNING {SUMMARY}",
            (
                project,
                agent_id,
                url,
                web_url,
                client_id,
                sealed,
                client_secret[-4:],
                user,
                user,
            ),
        )
        row = await cur.fetchone()
        assert row is not None
        return summary(row, user)

    async def describe(
        self, conn: DbConn, project: str, user: str, agent_id: str | None = None
    ) -> dict[str, Any]:
        where, extra = _scope_sql(agent_id)
        cur = await conn.execute(
            f"SELECT {SUMMARY} FROM conduit_connections WHERE {where}", (project, *extra)
        )
        row = await cur.fetchone()
        return summary(row, user) if row else {"connected": False}

    async def delete(self, conn: DbConn, project: str, agent_id: str | None = None) -> bool:
        where, extra = _scope_sql(agent_id)
        cur = await conn.execute(
            f"DELETE FROM conduit_connections WHERE {where}", (project, *extra)
        )
        return cur.rowcount > 0

    async def record(
        self,
        conn: DbConn,
        project: str,
        agent_id: str | None,
        error: ConduitUnavailable | None,
        *,
        version: str | None = None,
    ) -> None:
        """Health after a check: ok when error is None. With `version`, only if the
        credentials are still the ones that were checked."""
        where, extra = _scope_sql(agent_id)
        guard = " AND updated_at = %s::timestamptz" if version else ""
        params: tuple[Any, ...] = (project, *extra) + ((version,) if version else ())
        if error is None:
            await conn.execute(
                "UPDATE conduit_connections SET last_checked_at = clock_timestamp(),"
                " last_ok_at = clock_timestamp(), last_error_code = NULL, last_error = NULL"
                f" WHERE {where}{guard}",
                params,
            )
        else:
            await conn.execute(
                "UPDATE conduit_connections SET last_checked_at = clock_timestamp(),"
                f" last_error_code = %s, last_error = %s WHERE {where}{guard}",
                (error.code, error.message[:500], *params),
            )

    async def note(
        self, pool: DbPool, connection: Connection, error: ConduitUnavailable | None
    ) -> None:
        """What a run's call says about the connection: a credentials or protocol error
        marks it failing; a call that worked clears an earlier failure. Cheap: a write
        happens only when the stored state is about to change."""
        if error is None and not connection.unhealthy:
            return
        if error is not None and error.code not in HEALTH_CODES:
            return
        async with pool.connection() as conn:
            await self.record(
                conn, connection.project, connection.agent_id, error, version=connection.version
            )

    async def offered_tools(self, connection: Connection) -> list[dict[str, Any]]:
        """Granted tools a version may list, as `conduit.<tool>`."""
        tools = await self.client.list_tools(connection)
        return [
            {**t, "name": VERSION_PREFIX + t["name"], "remote_name": t["name"]}
            for t in tools
            if t["name"] not in SYSTEM_TOOLS
        ]


def run_url(run_id: str) -> str | None:
    """The run's page in Tracebase, for Conduit's approvers. http(s) only."""
    settings = get_settings()
    base = (settings.tracebase_web_url or settings.auth_issuer or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        return None
    return f"{base}/app/runs/{run_id}"


@dataclass(frozen=True)
class RunContext:
    """Who is calling Conduit, for the call's `_meta` (contract K3)."""

    run_id: str
    agent_id: str | None
    caller: dict[str, Any]

    def meta(self, step: int, index: int) -> CallMeta:
        return CallMeta(
            trace_id=self.run_id,
            trace_url=run_url(self.run_id),
            caller=self.caller,
            # The same call at the same place in the run: a retry, not a new call (TPR-22).
            idempotency_key=f"{self.run_id}:{step}:{index}",
        )


async def run_context(pool: DbPool, run_id: str) -> RunContext:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT r.agent_id, a.slug, v.number FROM runs r JOIN agents a ON a.id = r.agent_id"
            " JOIN agent_versions v ON v.id = r.version_id WHERE r.id = %s",
            (run_id,),
        )
        row = await cur.fetchone()
    if row is None:
        return RunContext(run_id, None, {"product": "tracebase"})
    return RunContext(
        run_id,
        row["agent_id"],
        {"product": "tracebase", "agent": row["slug"], "version": f"v{row['number']}"},
    )


async def web_url(pool: DbPool, project: str, agent_id: str | None = None) -> str | None:
    """The Conduit web origin a run's links use. No secrets needed."""
    async with pool.connection() as conn:
        return await web_url_of(conn, project, agent_id)


async def web_url_of(conn: DbConn, project: str, agent_id: str | None = None) -> str | None:
    cur = await conn.execute(
        "SELECT web_url FROM conduit_connections"
        " WHERE project_id = %s AND (agent_id = %s OR agent_id IS NULL)"
        " ORDER BY agent_id IS NULL LIMIT 1",
        (project, agent_id),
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
