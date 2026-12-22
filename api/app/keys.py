"""Model keys users bring (BYOK), sealed at rest.

AES-256-GCM with a random 96-bit nonce per seal, stored as nonce||ciphertext, the
same format as Conduit's tenant secrets. The additional data binds a ciphertext to
its row (project|provider|scope|owner), so a sealed key copied into another
project's or another user's row fails to open instead of decrypting. The sealing
key comes from TRACEBASE_SECRETS_KEY and never touches the database, so a dump
alone does not reveal a key.

Scope is chosen per key: `workspace` (owner NULL, shared with the project) or
`personal` (owner = the user). A run uses its creator's personal key for the
provider, else the workspace key, else none (app/runtime/model.py: ModelRouter).
"""

import base64
import hashlib
import logging
import os
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import Settings
from app.db import DbConn, DbPool
from app.runtime.model import KeyScope, ModelKeyMissing, ProviderKey

log = logging.getLogger(__name__)

# Public and fixed: anything sealed with it is effectively plaintext.
_DEV_KEY_MATERIAL = b"tracebase-insecure-development-key-do-not-use-in-production"
NONCE_BYTES = 12


class SecretsKeyError(ValueError):
    """TRACEBASE_SECRETS_KEY is set but unusable. The server refuses to start."""


class SecretBox:
    def __init__(self, key: bytes, *, insecure: bool = False):
        if len(key) != 32:
            raise SecretsKeyError(f"secrets key must be 32 bytes, got {len(key)}")
        self._aead = AESGCM(key)
        self.insecure = insecure

    @classmethod
    def from_settings(cls, settings: Settings) -> "SecretBox | None":
        """The box, or None when BYOK is disabled (no key and no dev flag)."""
        secret = settings.tracebase_secrets_key
        if secret is None or not secret.get_secret_value().strip():
            if not settings.tracebase_insecure_dev_secrets:
                return None
            log.warning(
                "BYOK is using the INSECURE development secrets key"
                " (TRACEBASE_INSECURE_DEV_SECRETS=true). Never use this in production."
            )
            return cls(hashlib.sha256(_DEV_KEY_MATERIAL).digest(), insecure=True)
        try:
            key = base64.b64decode(secret.get_secret_value().strip(), validate=True)
        except ValueError as exc:
            raise SecretsKeyError("TRACEBASE_SECRETS_KEY is not valid base64") from exc
        return cls(key)

    def seal(self, plaintext: str, aad: str) -> bytes:
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self._aead.encrypt(nonce, plaintext.encode(), aad.encode())

    def open(self, sealed: bytes, aad: str) -> str:
        if len(sealed) < NONCE_BYTES + 16:
            raise InvalidTag
        return self._aead.decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], aad.encode()).decode()


def aad(project: str, provider: str, scope: str, owner: str | None) -> str:
    return f"{project}|{provider}|{scope}|{owner or ''}"


def last4(key: str) -> str:
    return key[-4:]


SUMMARY = "provider, scope, owner, last4, base_url, created_by, created_at, updated_by, updated_at"


def summary(row: dict[str, Any], user: str) -> dict[str, Any]:
    """What the API may show about a key: never the key, never another user's id."""
    return {
        "provider": row["provider"],
        "scope": row["scope"],
        "last4": row["last4"],
        "base_url": row["base_url"],
        # Whether the caller saved the current value (always true for personal keys).
        "set_by_you": row["updated_by"] == user,
        "updated_at": row["updated_at"],
    }


@dataclass
class KeyStore:
    box: SecretBox

    async def list(self, conn: DbConn, project: str, user: str) -> list[dict[str, Any]]:
        cur = await conn.execute(
            f"SELECT {SUMMARY} FROM project_model_keys WHERE project_id = %s"
            " AND (scope = 'workspace' OR owner = %s) ORDER BY provider, scope DESC",
            (project, user),
        )
        return [summary(r, user) for r in await cur.fetchall()]

    async def put(
        self,
        conn: DbConn,
        *,
        project: str,
        provider: str,
        scope: KeyScope,
        user: str,
        key: str,
        base_url: str | None,
    ) -> dict[str, Any]:
        owner = user if scope == "personal" else None
        sealed = self.box.seal(key, aad(project, provider, scope, owner))
        cur = await conn.execute(
            "INSERT INTO project_model_keys (project_id, provider, scope, owner, sealed_key,"
            " last4, base_url, created_by, updated_by)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT (project_id, provider, scope, owner) DO UPDATE SET"
            " sealed_key = EXCLUDED.sealed_key, last4 = EXCLUDED.last4,"
            " base_url = EXCLUDED.base_url, updated_by = EXCLUDED.updated_by,"
            " updated_at = clock_timestamp()"
            f" RETURNING {SUMMARY}",
            (project, provider, scope, owner, sealed, last4(key), base_url, user, user),
        )
        row = await cur.fetchone()
        assert row is not None
        return summary(row, user)

    async def delete(
        self, conn: DbConn, *, project: str, provider: str, scope: KeyScope, user: str
    ) -> bool:
        cur = await conn.execute(
            "DELETE FROM project_model_keys WHERE project_id = %s AND provider = %s"
            " AND scope = %s AND owner IS NOT DISTINCT FROM %s",
            (project, provider, scope, user if scope == "personal" else None),
        )
        return cur.rowcount > 0

    async def get(
        self, conn: DbConn, *, project: str, provider: str, scope: KeyScope, user: str
    ) -> ProviderKey | None:
        cur = await conn.execute(
            "SELECT project_id, provider, scope, owner, sealed_key, base_url, updated_at"
            " FROM project_model_keys WHERE project_id = %s AND provider = %s AND scope = %s"
            " AND owner IS NOT DISTINCT FROM %s",
            (project, provider, scope, user if scope == "personal" else None),
        )
        row = await cur.fetchone()
        return self._unseal(row) if row else None

    async def resolve(
        self, pool: DbPool, project: str, provider: str, user: str
    ) -> ProviderKey | None:
        """The key a run by `user` uses: theirs, else the workspace's. Read every turn."""
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT project_id, provider, scope, owner, sealed_key, base_url, updated_at"
                " FROM project_model_keys WHERE project_id = %s AND provider = %s"
                " AND (scope = 'workspace' OR (scope = 'personal' AND owner = %s))"
                " ORDER BY scope = 'personal' DESC LIMIT 1",
                (project, provider, user),
            )
            row = await cur.fetchone()
        return self._unseal(row) if row else None

    async def usable(self, conn: DbConn, project: str, user: str) -> dict[str, set[str]]:
        """Per provider, the scopes the caller could run with: {'openai': {'workspace'}}."""
        cur = await conn.execute(
            "SELECT provider, scope FROM project_model_keys WHERE project_id = %s"
            " AND (scope = 'workspace' OR owner = %s)",
            (project, user),
        )
        out: dict[str, set[str]] = {}
        for row in await cur.fetchall():
            out.setdefault(row["provider"], set()).add(row["scope"])
        return out

    def _unseal(self, row: dict[str, Any]) -> ProviderKey:
        try:
            key = self.box.open(
                bytes(row["sealed_key"]),
                aad(row["project_id"], row["provider"], row["scope"], row["owner"]),
            )
        except InvalidTag:
            raise ModelKeyMissing(
                "The stored key can't be decrypted (the server's secrets key changed)."
                " Save the key again in Settings."
            ) from None
        return ProviderKey(
            api_key=key,
            scope=row["scope"],
            base_url=row["base_url"],
            version=(
                row["project_id"],
                row["provider"],
                row["scope"],
                row["owner"],
                row["updated_at"].isoformat(),
            ),
        )
