"""Gemini on Vertex AI, through Google's Gen AI SDK.

Enabled when GOOGLE_CLOUD_PROJECT is set; auth is Application Default Credentials
(`gcloud auth application-default login` locally, the service account on Cloud Run).
Conversion to and from SDK types is pure and unit-tested; the network call is not
exercised in CI.
"""

from collections.abc import AsyncIterator, Sequence
from dataclasses import replace
from time import perf_counter
from typing import Any

from google import genai
from google.genai import types

from app.runtime.model import (
    AssistantMessage,
    BudgetExceeded,
    Message,
    ModelError,
    ModelTurn,
    ToolCall,
    ToolSpec,
    Usage,
    UserMessage,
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


def from_response(response: types.GenerateContentResponse, model: str) -> ModelTurn:
    candidate = response.candidates[0] if response.candidates else None
    if candidate is None or candidate.content is None:
        reason = candidate.finish_reason if candidate else "no candidates"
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
    def __init__(self, project: str, location: str):
        self._client: Any = genai.Client(vertexai=True, project=project, location=location)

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
            count = await self._client.aio.models.count_tokens(
                model=model,
                contents=contents,
                config=types.CountTokensConfig(
                    system_instruction=system,
                    tools=[t for t in config.tools or [] if isinstance(t, types.Tool)] or None,
                ),
            )
            if count.total_tokens is None or count.total_tokens >= remaining_tokens:
                raise BudgetExceeded("Prompt leaves no room for a response within the token budget")
            config.max_output_tokens = remaining_tokens - count.total_tokens
            started = perf_counter()
            chunks = await self._client.aio.models.generate_content_stream(
                model=model, contents=contents, config=config
            )
            return await collect_stream(chunks, model, started)
        except ModelError:
            raise
        except Exception as exc:  # SDK raises several error types; all mean the same here.
            raise ModelError(f"Gemini call failed: {type(exc).__name__}: {exc}") from exc
