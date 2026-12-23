"""Project API tokens (`tbk_<id>_<secret>`): format, hashing, verification and the
route policy that says which token scope a request needs.

A token belongs to one project and acts there as role `service`. Its scopes:

    read          every GET (runs, traces, evals, agents, metrics, settings it can see)
    runs:write    start, cancel and rerun runs
    evals:write   versions, cases and evals; promote and roll back (when release
                  access lets members, or the token also has `admin`)
    admin         all of the above, plus agents and workspace settings

Every scope implies `read`. Some things stay with people whatever the scope:
managing API tokens and deciding approvals. A write route nobody classified is
refused (fail closed), so a new route needs a line in TOKEN_ROUTES before CI can
call it; tests/test_authz_matrix.py fails until it has one.

Only SHA-256 of the secret part is stored. The secret has 256 bits of entropy, so a
fast hash is enough (no password stretching needed), and the comparison is constant
time. Kept free of FastAPI and router imports so auth.py can use it.
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from typing import Literal

from app.db import DbPool

PREFIX = "tbk_"
TokenScope = Literal["read", "runs:write", "evals:write", "admin"]
SCOPES: tuple[TokenScope, ...] = ("read", "runs:write", "evals:write", "admin")

# tbk_ + 16 hex (the row id) + _ + 43 url-safe base64 characters (32 random bytes).
TOKEN_PATTERN = re.compile(r"^tbk_([0-9a-f]{16})_([A-Za-z0-9_-]{43})$")
# Compared against when the id is unknown, so a miss costs the same as a wrong secret.
_DUMMY_DIGEST = hashlib.sha256(b"tracebase-no-such-token").digest()


def digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


@dataclass(frozen=True)
class NewToken:
    id: str
    token: str
    secret_sha256: bytes

    @property
    def prefix(self) -> str:
        """What the UI shows after creation: enough to tell tokens apart, nothing usable."""
        return f"{PREFIX}{self.id}_"


def generate() -> NewToken:
    token_id = secrets.token_hex(8)
    secret = secrets.token_urlsafe(32)
    return NewToken(token_id, f"{PREFIX}{token_id}_{secret}", digest(secret))


def looks_like_token(value: str) -> bool:
    return value.startswith(PREFIX)


@dataclass(frozen=True)
class TokenIdentity:
    id: str
    project: str
    scopes: frozenset[str]


class TokenRejected(Exception):
    """The token isn't valid. `message` is safe to return to the caller."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


async def verify(pool: DbPool, token: str) -> TokenIdentity:
    """The token's identity, or TokenRejected. Stamps last_used_at at most once a minute."""
    match = TOKEN_PATTERN.match(token)
    if match is None:
        raise TokenRejected("Invalid token")
    token_id, secret = match.groups()
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT id, project_id, scopes, secret_sha256,"
            " coalesce(expires_at <= now(), false) AS expired,"
            " revoked_at IS NOT NULL AS revoked"
            " FROM api_tokens WHERE id = %s",
            (token_id,),
        )
        row = await cur.fetchone()
        stored = bytes(row["secret_sha256"]) if row else _DUMMY_DIGEST
        if not hmac.compare_digest(stored, digest(secret)) or row is None:
            raise TokenRejected("Invalid token")
        # The secret matched: it's the holder asking, so the specific reason is safe to give.
        if row["revoked"]:
            raise TokenRejected("This API token was revoked. Create a new one in Settings.")
        if row["expired"]:
            raise TokenRejected("This API token has expired. Create a new one in Settings.")
        await conn.execute(
            "UPDATE api_tokens SET last_used_at = now() WHERE id = %s"
            " AND (last_used_at IS NULL OR last_used_at < now() - interval '1 minute')",
            (token_id,),
        )
    return TokenIdentity(row["id"], row["project_id"], frozenset(row["scopes"]))


# ---------------------------------------------------------------- route policy

# (methods, path template pattern, scope needed). First match wins. None: people only.
# Paths are FastAPI route templates ("/runs/{run_id}/cancel"), not concrete URLs.
_WRITE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_ANY = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"})
TOKEN_ROUTES: tuple[tuple[frozenset[str], re.Pattern[str], TokenScope | None], ...] = (
    # Tokens never manage tokens, so a leaked one can't mint its own replacements.
    (_ANY, re.compile(r"^/settings/api-tokens(/|$)"), None),
    # Approving a held tool call is a person's decision by design.
    (_WRITE, re.compile(r"^/runs/[^/]+/approvals(/|$)"), None),
    (_WRITE, re.compile(r"^/agents/[^/]+/runs$"), "runs:write"),
    (_WRITE, re.compile(r"^/runs(/|$)"), "runs:write"),
    (
        _WRITE,
        re.compile(r"^/agents/[^/]+/(versions|cases|evals|promote|rollback)(/|$)"),
        "evals:write",
    ),
    (_WRITE, re.compile(r"^/evals(/|$)"), "evals:write"),
    (_WRITE, re.compile(r"^/agents(/|$)"), "admin"),
    (_WRITE, re.compile(r"^/settings(/|$)"), "admin"),
)


def required_scope(method: str, path: str) -> TokenScope | None:
    """The scope a token needs for this route, or None when tokens may not call it."""
    method = method.upper()
    for methods, pattern, scope in TOKEN_ROUTES:
        if method in methods and pattern.match(path):
            return scope
    if method in ("GET", "HEAD"):
        return "read"
    return None


def allows(scopes: frozenset[str], needed: TokenScope) -> bool:
    return "admin" in scopes or needed == "read" or needed in scopes
