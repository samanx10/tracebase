"""Tools an agent version can be given. A version lists tool names; this is the registry.

Risk is a promise about retries. A `low` risk tool is safe to call twice: a worker
that dies mid-call has it run again on resume, and an eval may run it live when the
recording doesn't match. A `high` risk tool changes something outside the agent: it
needs approval, never runs twice (an unknown outcome is reported, not retried) and
never runs live in an eval.

A tool that has side effects of its own can de-duplicate them: with
`takes_context=True` it gets a ToolContext whose `idempotency_key`
(`<run_id>:<step>:<index>`) is the same on every attempt of the same call.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from app.runtime.model import ToolSpec
from app.tools.directory import LookupUserArgs, lookup_user
from app.tools.reset import ResetArgs, simulate_reset
from app.tools.runbooks import SearchRunbooksArgs, search_runbooks


@dataclass(frozen=True)
class ToolContext:
    """Where a call sits in its run. The same for every attempt of the same call."""

    run_id: str
    step: int
    index: int
    idempotency_key: str


@dataclass(frozen=True)
class Tool:
    spec: ToolSpec
    args_model: type[BaseModel]
    fn: Callable[..., dict[str, Any]]
    # high = changes something outside the agent (an account, a ticket). The approval
    # policy (app/runtime/approval.py) decides whether a high-risk call may run.
    risk: Literal["low", "high"] = "low"
    # True: fn(args, context) gets the call's ToolContext. False: fn(args).
    takes_context: bool = False

    def run(self, raw_args: dict[str, Any], context: ToolContext | None = None) -> dict[str, Any]:
        """Validates arguments, then runs. Raises ToolArgsError on bad arguments."""
        try:
            args = self.args_model.model_validate(raw_args)
        except ValidationError as exc:
            raise ToolArgsError(exc.errors(include_url=False, include_context=False)) from exc
        if self.takes_context:
            if context is None:
                raise ValueError(f"{self.spec.name} needs a ToolContext")
            return self.fn(args, context)
        return self.fn(args)


class ToolArgsError(Exception):
    def __init__(self, errors: list[Any]):
        super().__init__("invalid tool arguments")
        self.errors = errors


def _spec(name: str, description: str, args_model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name=name, description=description, parameters=args_model.model_json_schema())


REGISTRY: dict[str, Tool] = {
    "lookup_user": Tool(
        spec=_spec(
            "lookup_user",
            "Look up one test user at acme.test in the staff directory."
            " Returns their name, department, account status and whether MFA is enrolled.",
            LookupUserArgs,
        ),
        args_model=LookupUserArgs,
        fn=lookup_user,
    ),
    "reset_password": Tool(
        spec=_spec(
            "reset_password",
            "Simulate a password reset for a test user at acme.test. Requires human approval.",
            ResetArgs,
        ),
        args_model=ResetArgs,
        fn=simulate_reset,
        risk="high",
    ),
    "search_runbooks": Tool(
        spec=_spec(
            "search_runbooks",
            "Search the IT runbooks by keywords."
            " Returns the best matches with an id, title and snippet.",
            SearchRunbooksArgs,
        ),
        args_model=SearchRunbooksArgs,
        fn=search_runbooks,
    ),
}
