"""Request dependencies: the pool and the caller's project scope."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from app.auth import Principal, current_principal
from app.db import DbPool


def get_pool(request: Request) -> DbPool:
    return request.app.state.pool


@dataclass(frozen=True)
class Scope:
    """Who is calling and which project they act in. Every query filters on `project`."""

    project: str
    user: str
    role: str

    @property
    def is_demo(self) -> bool:
        return self.role == "demo"


def require_scope(principal: Annotated[Principal, Depends(current_principal)]) -> Scope:
    if not principal.workspace:
        # Signed in but no project yet (onboarding not finished).
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No project. Finish onboarding first.")
    # Anonymous identities share an auth workspace marker, not product data.
    project = f"demo_{principal.sub}" if principal.role == "demo" else principal.workspace
    return Scope(project=project, user=principal.sub, role=principal.role)


Pool = Annotated[DbPool, Depends(get_pool)]
CurrentScope = Annotated[Scope, Depends(require_scope)]
