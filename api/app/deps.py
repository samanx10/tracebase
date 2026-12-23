"""Request dependencies: the pool, the caller's project scope and their role in it.

Gating a route:

    @router.put("/settings/thing")
    async def put_thing(scope: AdminScope, ...)          # admin or owner

    scope: Annotated[Scope, Depends(require_role("owner"))]   # any level

`CurrentScope` admits everyone with a project, including demo sessions, which act in
their own sandbox project, and API tokens, whose scopes are checked here against the
route (app/token_auth.py: TOKEN_ROUTES). Use `MemberScope` (or higher) for writes a demo session
must not make. Inside a handler, `ensure_role(scope, "admin")` does the same check
when the level depends on the request (for example a key's scope).
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from app import token_auth
from app.auth import ROLES, HumanRole, Principal, Role, current_principal
from app.db import DbPool
from app.errors import ApiError

ROLE_RANK: dict[HumanRole, int] = {role: rank for rank, role in enumerate(ROLES)}


def get_pool(request: Request) -> DbPool:
    return request.app.state.pool


@dataclass(frozen=True)
class Scope:
    """Who is calling and which project they act in. Every query filters on `project`."""

    project: str
    user: str
    role: Role
    # API tokens only (role `service`).
    token_scopes: frozenset[str] = frozenset()

    @property
    def is_demo(self) -> bool:
        return self.role == "demo"

    @property
    def is_service(self) -> bool:
        return self.role == "service"

    @property
    def is_admin(self) -> bool:
        return self.at_least("admin")

    @property
    def rank_role(self) -> HumanRole:
        """The human role this caller ranks as. A token is a member, or an admin with
        the `admin` scope; it never ranks as the owner."""
        if self.role == "service":
            return "admin" if "admin" in self.token_scopes else "member"
        return self.role

    def at_least(self, minimum: HumanRole) -> bool:
        return ROLE_RANK[self.rank_role] >= ROLE_RANK[minimum]


def _check_token_route(request: Request, principal: Principal) -> None:
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    needed = token_auth.required_scope(request.method, path)
    if needed is None:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "token_not_allowed",
            "API tokens can't do this. Sign in to Tracebase to do it yourself.",
        )
    if not token_auth.allows(principal.token_scopes, needed):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "token_scope",
            f"This API token doesn't have the {needed} scope. Create one that does in Settings.",
        )


def require_scope(
    request: Request, principal: Annotated[Principal, Depends(current_principal)]
) -> Scope:
    if not principal.workspace:
        # Signed in but no project yet (onboarding not finished).
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No project. Finish onboarding first.")
    if principal.role == "service":
        _check_token_route(request, principal)
    # Anonymous identities share an auth workspace marker, not product data.
    project = f"demo_{principal.sub}" if principal.role == "demo" else principal.workspace
    return Scope(
        project=project,
        user=principal.sub,
        role=principal.role,
        token_scopes=principal.token_scopes,
    )


def role_error(scope: Scope, minimum: HumanRole) -> ApiError:
    """403 for a caller below `minimum`. Demo sessions get the code they always had."""
    if scope.is_demo:
        return ApiError(
            status.HTTP_403_FORBIDDEN,
            "demo_read_only",
            "Demo sessions can't change workspace settings. Sign in to use your own workspace.",
        )
    if scope.is_service:
        if minimum == "owner":
            return ApiError(
                status.HTTP_403_FORBIDDEN, "token_not_allowed", "API tokens can't do this."
            )
        return ApiError(
            status.HTTP_403_FORBIDDEN,
            "token_scope",
            "This API token doesn't have the admin scope. Create one that does in Settings.",
        )
    who = "the workspace owner" if minimum == "owner" else f"workspace {minimum}s"
    return ApiError(
        status.HTTP_403_FORBIDDEN,
        "role_required",
        f"Only {who} can do this. Ask an admin of this workspace.",
    )


def ensure_role(scope: Scope, minimum: HumanRole) -> None:
    if not scope.at_least(minimum):
        raise role_error(scope, minimum)


def require_role(minimum: HumanRole) -> Callable[[Scope], Scope]:
    """A dependency that returns the caller's Scope, or 403s below `minimum`."""

    def dependency(scope: Annotated[Scope, Depends(require_scope)]) -> Scope:
        ensure_role(scope, minimum)
        return scope

    dependency.__name__ = f"require_{minimum}"
    return dependency


Pool = Annotated[DbPool, Depends(get_pool)]
CurrentScope = Annotated[Scope, Depends(require_scope)]
MemberScope = Annotated[Scope, Depends(require_role("member"))]
AdminScope = Annotated[Scope, Depends(require_role("admin"))]
OwnerScope = Annotated[Scope, Depends(require_role("owner"))]
