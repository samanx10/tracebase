"""Who is calling: a JWT minted by the web app (Better Auth JWT plugin), checked
against its JWKS, or a project API token (`tbk_...`, app/token_auth.py).

Only claims from a token whose signature, issuer, audience and expiry all check out
are trusted. Nothing from the request body or unverified headers is used for identity.
"""

from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Literal, cast

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app import token_auth
from app.config import Settings, get_settings

# Asymmetric algorithms only. Never accept HS* (key confusion) or "none".
ALLOWED_ALGORITHMS = ["EdDSA", "ES256", "RS256", "PS256"]
REQUIRED_CLAIMS = ["sub", "iss", "aud", "exp", "iat"]

bearer = HTTPBearer(auto_error=False)

# A person's role in the workspace named by the token, lowest first. `demo` is an
# anonymous identity confined to its own sandbox project (see deps.require_scope).
HumanRole = Literal["demo", "member", "admin", "owner"]
ROLES: tuple[HumanRole, ...] = ("demo", "member", "admin", "owner")
# `service` is a project API token. It ranks as a member, or as an admin when it has
# the `admin` scope (deps.Scope.rank_role), and never comes from a JWT claim.
Role = Literal[HumanRole, "service"]
# Tokens minted before roles existed carry `role: "user"` or no role at all. They
# last 15 minutes, and get the least privilege a signed-in person can have.
LEGACY_ROLES: dict[str, HumanRole] = {"user": "member"}


@dataclass(frozen=True)
class Principal:
    sub: str
    role: Role
    workspace: str | None
    # Set for API tokens only: the scopes the token was created with.
    token_scopes: frozenset[str] = frozenset()


def parse_role(value: object) -> HumanRole:
    """The role claim as a Role. Raises ValueError for anything that isn't one."""
    if value is None:
        return "member"
    if not isinstance(value, str):
        raise ValueError("role claim must be a string")
    if value in LEGACY_ROLES:
        return LEGACY_ROLES[value]
    if value not in ROLES:
        raise ValueError(f"unknown role {value!r}")
    return cast(HumanRole, value)


@lru_cache
def get_jwks_client() -> jwt.PyJWKClient:
    # PyJWKClient caches keys and refetches on an unknown `kid` (key rotation).
    return jwt.PyJWKClient(get_settings().auth_jwks_url, cache_keys=True, lifespan=300)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def verify_token(token: str, settings: Settings, jwks: jwt.PyJWKClient) -> Principal:
    try:
        signing_key = jwks.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=ALLOWED_ALGORITHMS,
            audience=settings.auth_audience,
            issuer=settings.auth_issuer,
            options={"require": REQUIRED_CLAIMS},
            leeway=10,
        )
    except jwt.PyJWKClientConnectionError as exc:
        # Can't reach the key set: a server problem, not the caller's fault.
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Key set unavailable") from exc
    except jwt.PyJWTError as exc:
        # Covers bad signature, expired, wrong iss/aud, unknown kid, malformed token.
        raise _unauthorized("Invalid token") from exc

    try:
        role = parse_role(claims.get("role"))
    except ValueError as exc:
        # An unknown role is a misconfigured issuer: refuse rather than guess a level.
        raise _unauthorized("Invalid token") from exc
    workspace = claims.get(settings.workspace_claim)
    return Principal(
        sub=claims["sub"],
        role=role,
        workspace=workspace if isinstance(workspace, str) else None,
    )


async def verify_api_token(request: Request, token: str) -> Principal:
    pool = getattr(request.app.state, "pool", None)
    if pool is None:
        # An app without a database (the kit's bare app) has no tokens to check.
        raise _unauthorized("Invalid token")
    try:
        identity = await token_auth.verify(pool, token)
    except token_auth.TokenRejected as exc:
        raise _unauthorized(exc.message) from exc
    return Principal(
        sub=f"apitoken:{identity.id}",
        role="service",
        workspace=identity.project,
        token_scopes=identity.scopes,
    )


async def current_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
    jwks: Annotated[jwt.PyJWKClient, Depends(get_jwks_client)],
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Missing bearer token")
    if token_auth.looks_like_token(credentials.credentials):
        return await verify_api_token(request, credentials.credentials)
    return verify_token(credentials.credentials, settings, jwks)
