"""Gemini through Google's Gen AI SDK: AI Studio with the user's key, or Vertex AI.

Two providers share this adapter:
- `gemini`: the user's AI Studio API key (BYOK), `genai.Client(api_key=...)`.
- `vertex`: optional and server-side, only when GOOGLE_CLOUD_PROJECT is set; auth
  is Application Default Credentials and the operator pays.
Conversion to and from SDK types is pure and unit-tested; the network call is not
exercised in CI. The SDK's `types.Content` is the provider content (it carries
thought signatures as bytes); the codec below stores it in checkpoints.
"""

from collections.abc import AsyncIterator, Sequence
from dataclasses import replace
from time import perf_counter
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.net import blocked_reason, safe_sdk_client
from app.runtime import codecs
from app.runtime.model import (
    AssistantMessage,
    BudgetExceeded,
    Message,
    ModelError,
    ModelRefused,
    ModelTurn,
    ModelUnavailable,
    ToolCall,
    ToolSpec,
    Usage,
    UserMessage,
    estimate_prompt_tokens,
)
from app.runtime.provider_errors import from_status, redact, retry_after

codecs.register(
    "gemini",
    codecs.Codec(
        handles=lambda c: isinstance(c, types.Content),
        encode=lambda c: c.model_dump(mode="json", exclude_none=True),
        # The SDK decodes the base64 thought signatures back to bytes.
        decode=types.Content.model_validate,
    ),
)


def to_contents(messages: Sequence[Message]) -> list[types.Content]:
    contents: list[types.Content] = []
    for m in messages:
        if isinstance(m, UserMessage):
            contents.append(types.Content(role="user", parts=[types.Part.from_text(text=m.text)]))
        elif isinstance(m, AssistantMessage):
            if isinstance(m.provider_content, types.Content):
                # Verbatim: keeps thought signatures Gemini requires on the next turn.
                contents.append(m.provider_content)
                continue
            parts = [types.Part.from_text(text=m.text)] if m.text else []
            parts += [types.Part.from_function_call(name=c.name, args=c.args) for c in m.tool_calls]
            contents.append(types.Content(role="model", parts=parts))
        else:
            part = types.Part.from_function_response(name=m.call.name, response=m.result)
            # Results of one turn's parallel calls go back together, in one content.
            last = contents[-1] if contents else None
            if last is not None and last.role == "user" and _only_function_responses(last):
                (last.parts or []).append(part)
            else:
                contents.append(types.Content(role="user", parts=[part]))
    return contents


def _only_function_responses(content: types.Content) -> bool:
    return bool(content.parts) and all(p.function_response is not None for p in content.parts)


def to_config(system: str, tools: Sequence[ToolSpec]) -> types.GenerateContentConfig:
    declarations = [
        types.FunctionDeclaration(
            name=t.name, description=t.description, parameters_json_schema=t.parameters
        )
        for t in tools
    ]
    return types.GenerateContentConfig(
        system_instruction=system,
        tools=[types.Tool(function_declarations=declarations)] if declarations else None,
        # The agent loop executes tools itself, so it can trace and bound them.
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )


# Finish reasons that mean the model (or its safety layer) declined.
REFUSALS = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}


def from_response(response: types.GenerateContentResponse, model: str) -> ModelTurn:
    candidate = response.candidates[0] if response.candidates else None
    if candidate is None or candidate.content is None:
        reason = candidate.finish_reason if candidate else "no candidates"
        if str(reason).rsplit(".", 1)[-1] in REFUSALS:
            raise ModelRefused(f"Gemini declined this request ({reason})")
        raise ModelError(f"Gemini returned no content ({reason})")

    calls = tuple(
        ToolCall(id=fc.id or f"call_{i}", name=fc.name or "", args=dict(fc.args or {}))
        for i, fc in enumerate(response.function_calls or [], start=1)
    )
    text = None
    if not calls:
        text = "".join(p.text for p in candidate.content.parts or [] if p.text and not p.thought)
    return ModelTurn(
        text=text,
        tool_calls=calls,
        usage=_usage(response.usage_metadata),
        model=model,
        provider_content=candidate.content,
    )


def _usage(meta: types.GenerateContentResponseUsageMetadata | None) -> Usage:
    if meta is None:
        return Usage()
    cached = meta.cached_content_token_count or 0
    return Usage(
        # prompt_token_count includes cached tokens; split them so each is priced once.
        input_tokens=max(0, (meta.prompt_token_count or 0) - cached)
        + (meta.tool_use_prompt_token_count or 0),
        # Thinking tokens are billed as output.
        output_tokens=(meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0),
        cached_input_tokens=cached,
    )


async def collect_stream(
    chunks: AsyncIterator[types.GenerateContentResponse], model: str, started: float
) -> ModelTurn:
    parts: list[types.Part] = []
    usage = None
    ttft_ms = None
    async for chunk in chunks:
        # Usage is cumulative and can arrive separately from the final answer.
        if chunk.usage_metadata is not None:
            usage = chunk.usage_metadata
        if not chunk.candidates or not (content := chunk.candidates[0].content):
            continue
        for part in content.parts or []:
            if ttft_ms is None and not part.thought and (part.text or part.function_call):
                ttft_ms = round((perf_counter() - started) * 1000)
            parts.append(part)
    if not usage or not usage.prompt_token_count:
        raise ModelError("Gemini returned no token accounting")
    if not parts:
        raise ModelError("Gemini returned no content")
    response = types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts))],
        usage_metadata=usage,
    )
    return replace(from_response(response, model), ttft_ms=ttft_ms)


class GeminiModelClient:
    """`GeminiModelClient(api_key=...)` for AI Studio, or `(project=..., location=...)`
    for Vertex AI with Application Default Credentials."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        project: str | None = None,
        location: str = "global",
    ):
        if (api_key is None) == (project is None):
            raise ValueError("give exactly one of api_key (AI Studio) or project (Vertex AI)")
        self._key = api_key
        self._vertex = project is not None
        self._label = "Vertex AI" if self._vertex else "Gemini"
        if self._vertex:
            self._client: Any = genai.Client(vertexai=True, project=project, location=location)
        else:
            # W8 (K8): AI Studio calls go through the connect-time address check
            # (app/net.py). Vertex uses Google's own authorized transport.
            self._client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(
                    httpx_async_client=safe_sdk_client(allow_private=False)
                ),
            )

    async def _count(
        self,
        model: str,
        system: str,
        contents: list[types.Content],
        config: types.GenerateContentConfig,
        tools: Sequence[ToolSpec],
    ) -> int:
        if self._vertex:
            count = await self._client.aio.models.count_tokens(
                model=model,
                contents=contents,
                config=types.CountTokensConfig(
                    system_instruction=system,
                    tools=[t for t in config.tools or [] if isinstance(t, types.Tool)] or None,
                ),
            )
            return count.total_tokens if count.total_tokens is not None else remaining_unknown()
        # The Gemini API counts contents only; estimate the system prompt and tools.
        count = await self._client.aio.models.count_tokens(model=model, contents=contents)
        if count.total_tokens is None:
            return remaining_unknown()
        return count.total_tokens + estimate_prompt_tokens(system, [], tools)

    async def generate(
        self,
        *,
        model: str,
        system: str,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        remaining_tokens: int,
    ) -> ModelTurn:
        try:
            contents = to_contents(messages)
            config = to_config(system, tools)
            prompt = await self._count(model, system, contents, config, tools)
            if prompt >= remaining_tokens:
                raise BudgetExceeded("Prompt leaves no room for a response within the token budget")
            config.max_output_tokens = remaining_tokens - prompt
            started = perf_counter()
            chunks = await self._client.aio.models.generate_content_stream(
                model=model, contents=contents, config=config
            )
            return await collect_stream(chunks, model, started)
        except ModelError:
            raise
        except genai_errors.APIError as exc:
            raise from_status(
                self._label,
                exc.code or 0,
                exc.message or "",
                self._key,
                retry_after=retry_after(getattr(getattr(exc, "response", None), "headers", None)),
            ) from None
        except Exception as exc:  # Transport and SDK errors; all mean the same here.
            if reason := blocked_reason(exc):
                raise ModelUnavailable(f"Refused to call {self._label}: {reason}") from None
            detail = redact(f"{type(exc).__name__}: {exc}", self._key)[:240]
            raise ModelError(f"{self._label} call failed: {detail}") from None


def remaining_unknown() -> int:
    raise ModelError("Gemini returned no token count")
