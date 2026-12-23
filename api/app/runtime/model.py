"""Provider-neutral model interface.

The agent loop only ever sees these types. Each provider adapter converts to and
from its own SDK, so the loop, the traces and the evals don't change when the
model does, and the whole runtime runs offline against FakeModelClient.
"""

import json
import math
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Protocol

if TYPE_CHECKING:
    from app.conduit import ConduitHub
    from app.db import DbPool
    from app.runtime.providers import ModelRef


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
    # and Anthropic need this: thought/thinking signatures can't be rebuilt from text.
    # Checkpoints store it through the codec registry (app/runtime/codecs.py).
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
    """The provider failed or returned something unusable. The run fails with `code`.

    Messages are shown to users and stored on runs and spans: adapters build them
    from status codes and redacted provider text, never from key material.
    """

    code: ClassVar[str] = "model_error"

    def __init__(
        self, message: str = "", *, status: int | None = None, retry_after: float | None = None
    ):
        super().__init__(message)
        # The provider's HTTP status when it answered with one: the call was refused,
        # so nothing was generated or billed. None for transport errors and timeouts.
        self.status = status
        # Seconds the provider asked us to wait (Retry-After), when it said.
        self.retry_after = retry_after


# Provider failures worth trying again later: rate limits, 5xx, timeouts, transport.
RETRYABLE_CODES = frozenset({"model_rate_limited", "model_error", "model_timeout"})


class BudgetExceeded(ModelError):
    """A model call would exceed the run or demo allowance."""

    code = "budget_exceeded"


class SpendLimitExceeded(BudgetExceeded):
    """A call cannot reserve its monetary budget, or the project's daily cap is reached."""

    code = "spend_cap"


class ModelUnavailable(ModelError):
    """No client can serve this model here (unknown provider, Vertex not configured)."""

    code = "model_unavailable"


class ModelKeyMissing(ModelUnavailable):
    """The provider needs a key and neither the run's creator nor the workspace has one."""

    code = "model_key_missing"


class ModelAuthError(ModelError):
    """The provider rejected the key (401/403)."""

    code = "model_auth_failed"


class ModelRateLimited(ModelError):
    """The provider refused for rate limit, quota or billing reasons (429/402)."""

    code = "model_rate_limited"


class ModelQuotaExceeded(ModelError):
    """The account is out of credit or quota (402, or 429 insufficient_quota). Waiting
    won't fix it, so it is never retried."""

    code = "model_quota_exceeded"


class ModelNotFound(ModelError):
    """The provider doesn't serve this model id to this key (404)."""

    code = "model_not_found"


class ModelBadRequest(ModelError):
    """The provider rejected the request itself (400/413/422)."""

    code = "model_bad_request"


class ModelTimeout(ModelError):
    """The provider's own HTTP timeout fired (the loop's deadline is separate)."""

    code = "model_timeout"


class ModelRefused(ModelError):
    """The model declined to answer (refusal or content filter). A behaviour outcome."""

    code = "model_refused"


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


def estimate_prompt_tokens(
    system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
) -> int:
    """A deliberately high local estimate (3 characters per token plus per-message
    overhead), for adapters whose providers have no free pre-count in the request
    path. The loop still charges the provider's reported usage afterwards."""
    chars = len(system) + sum(
        len(t.name) + len(t.description) + len(json.dumps(t.parameters)) for t in tools
    )
    for m in messages:
        if isinstance(m, UserMessage):
            chars += len(m.text)
        elif isinstance(m, AssistantMessage):
            chars += len(m.text or "") + sum(len(json.dumps(c.args)) + 32 for c in m.tool_calls)
        else:
            chars += len(json.dumps(m.result)) + 32
    return math.ceil(chars / 3) + 16 * (len(messages) + 1)


# Upper bound on one response, whatever the remaining run budget allows.
MAX_OUTPUT_TOKENS = 16_000


def output_allowance(
    system: str, messages: Sequence[Message], tools: Sequence[ToolSpec], remaining_tokens: int
) -> int:
    estimate = estimate_prompt_tokens(system, messages, tools)
    if estimate >= remaining_tokens:
        raise BudgetExceeded("Prompt leaves no room for a response within the token budget")
    return min(remaining_tokens - estimate, MAX_OUTPUT_TOKENS)


Funding = Literal["free", "server", "byok"]
KeyScope = Literal["workspace", "personal"]


@dataclass(frozen=True)
class ProviderKey:
    """A user-supplied key, unsealed for one model turn. Never logged or stored as is."""

    api_key: str = field(repr=False)
    scope: KeyScope
    base_url: str | None
    # Identity and version of the stored row: a new updated_at means a new client.
    version: tuple[str, str, str, str | None, str]


@dataclass(frozen=True)
class Resolved:
    client: ModelClient
    ref: "ModelRef"
    funding: Funding
    # workspace | personal for BYOK, server for a server-side provider, None for fake.
    key_scope: str | None


KeyLookup = Callable[["DbPool", str, str, str], Awaitable[ProviderKey | None]]
ClientFactory = Callable[[ProviderKey], ModelClient]


class ModelRouter:
    """Resolves a model reference to a client, per run and per turn.

    `clients` are fixed, process-wide clients: `fake` (offline, free) and, when the
    server has a GCP project, `vertex` (paid by the operator). `factories` build a
    client from a user's key for the BYOK providers; `keys` finds that key at call
    time, so rotating or deleting a key takes effect on the next model turn.
    """

    CACHE_SIZE = 128

    def __init__(
        self,
        clients: dict[str, ModelClient] | None = None,
        *,
        factories: dict[str, ClientFactory] | None = None,
        keys: KeyLookup | None = None,
        byok_disabled_reason: str | None = None,
        conduit: "ConduitHub | None" = None,
    ):
        # Conduit tools ride along with the models: the run loop gets both from here.
        self.conduit = conduit
        self._clients = dict(clients or {})
        self._factories = dict(factories or {})
        self._keys = keys
        self._byok_disabled_reason = byok_disabled_reason
        self._cache: OrderedDict[tuple[str, str, str, str | None, str], ModelClient] = OrderedDict()

    @property
    def static_providers(self) -> set[str]:
        return set(self._clients)

    @property
    def byok_providers(self) -> set[str]:
        return set(self._factories)

    def static_client(self, provider: str) -> ModelClient | None:
        return self._clients.get(provider)

    def factory(self, provider: str) -> ClientFactory | None:
        return self._factories.get(provider)

    async def resolve(
        self, pool: "DbPool", *, project: str, user: str, ref: "ModelRef", is_demo: bool = False
    ) -> Resolved:
        from app.runtime.providers import PROVIDERS

        static = self._clients.get(ref.provider)
        if static is not None:
            funding: Funding = "free" if ref.provider == "fake" else "server"
            return Resolved(static, ref, funding, None if funding == "free" else "server")
        info = PROVIDERS.get(ref.provider)
        label = info.label if info else ref.provider
        factory = self._factories.get(ref.provider)
        if factory is None:
            if ref.provider == "vertex":
                raise ModelUnavailable(
                    "Vertex AI isn't configured on this server (GOOGLE_CLOUD_PROJECT is unset)."
                    " Use the gemini provider with your own key instead."
                )
            raise ModelUnavailable(f"No model client configured for {ref}")
        if is_demo:
            raise ModelKeyMissing(
                "Demo sessions run the offline fake models only. Sign in and add a key for"
                f" {label} in Settings to run this version."
            )
        if self._keys is None:
            raise ModelKeyMissing(
                self._byok_disabled_reason
                or f"Model keys are disabled on this server, so {label} can't run."
            )
        key = await self._keys(pool, project, ref.provider, user)
        if key is None:
            raise ModelKeyMissing(
                f"No {label} key for this run. Add one in Settings (for you or the workspace)."
            )
        client = self._cache.get(key.version)
        if client is None:
            client = factory(key)
            self._cache[key.version] = client
            while len(self._cache) > self.CACHE_SIZE:
                self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(key.version)
        return Resolved(client, ref, "byok", key.scope)
