"""Tools an agent version can be given. A version lists tool names; this is the registry."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from app.runtime.model import ToolSpec
from app.tools.reset import ResetArgs, simulate_reset
from app.tools.runbooks import SearchRunbooksArgs, search_runbooks


@dataclass(frozen=True)
class Tool:
    spec: ToolSpec
    args_model: type[BaseModel]
    fn: Callable[[Any], dict[str, Any]]
    # high = changes something outside the agent (an account, a ticket). The approval
    # policy (app/runtime/approval.py) decides whether a high-risk call may run.
    risk: Literal["low", "high"] = "low"

    def run(self, raw_args: dict[str, Any]) -> dict[str, Any]:
        """Validates arguments, then runs. Raises ToolArgsError on bad arguments."""
        try:
            args = self.args_model.model_validate(raw_args)
        except ValidationError as exc:
            raise ToolArgsError(exc.errors(include_url=False, include_context=False)) from exc
        return self.fn(args)


class ToolArgsError(Exception):
    def __init__(self, errors: list[Any]):
        super().__init__("invalid tool arguments")
        self.errors = errors


def _spec(name: str, description: str, args_model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name=name, description=description, parameters=args_model.model_json_schema())


REGISTRY: dict[str, Tool] = {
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
