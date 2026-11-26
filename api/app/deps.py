"""Request dependencies: the pool, the model router, and the caller's project scope."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from psycopg_pool import AsyncConnectionPool

from app.auth import Principal, current_principal
from app.runtime.model import ModelRouter


def get_pool(request: Request) -> AsyncConnectionPool:
    return request.app.state.pool


def get_models(request: Request) -> ModelRouter:
    return request.app.state.models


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
    return Scope(project=principal.workspace, user=principal.sub, role=principal.role)


Pool = Annotated[AsyncConnectionPool, Depends(get_pool)]
Models = Annotated[ModelRouter, Depends(get_models)]
CurrentScope = Annotated[Scope, Depends(require_scope)]
