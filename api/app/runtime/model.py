"""Provider-neutral model interface.

The agent loop only ever sees these types. Each provider adapter converts to and
from its own SDK, so the loop, the traces and the evals don't change when the
model does, and the whole runtime runs offline against FakeModelClient.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    # JSON Schema for the arguments object.
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    # Input tokens served from the provider's cache; billed at a different rate.
    cached_input_tokens: int = 0


@dataclass(frozen=True)
class UserMessage:
    text: str


@dataclass(frozen=True)
class AssistantMessage:
    text: str | None
    tool_calls: tuple[ToolCall, ...] = ()
    # The provider's own message object, sent back verbatim on the next turn. Gemini
    # needs this: its parts carry thought signatures that can't be rebuilt from text.
    provider_content: Any = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ToolResultMessage:
    call: ToolCall
    result: dict[str, Any]


Message = UserMessage | AssistantMessage | ToolResultMessage


@dataclass(frozen=True)
class ModelTurn:
    text: str | None
    tool_calls: tuple[ToolCall, ...]
    usage: Usage
    model: str
    provider_content: Any = field(default=None, compare=False, repr=False)
    ttft_ms: int | None = None

    def as_message(self) -> AssistantMessage:
        return AssistantMessage(self.text, self.tool_calls, self.provider_content)


class ModelError(Exception):
    """The provider failed or returned something unusable. The run fails with `model_error`."""


class BudgetExceeded(ModelError):
    """A model call would exceed the run or demo allowance."""


class SpendLimitExceeded(BudgetExceeded):
    """A paid call cannot reserve its monetary budget before dispatch."""


class ModelUnavailable(ModelError):
    """No client is configured for this model (e.g. Gemini without a GCP project)."""


class ModelClient(Protocol):
    async def generate(
        self,
        *,
        model: str,
        system: str,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        remaining_tokens: int,
    ) -> ModelTurn: ...


class ModelRouter:
    """Picks the client by model name prefix: `fake-*` offline, `gemini-*` on Vertex AI."""

    def __init__(self, clients: dict[str, ModelClient]):
        self._clients = clients

    def client_for(self, model: str) -> ModelClient:
        prefix = model.split("-", 1)[0]
        client = self._clients.get(prefix)
        if client is None:
            raise ModelUnavailable(f"No model client configured for {model!r}")
        return client
