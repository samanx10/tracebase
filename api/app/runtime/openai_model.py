"""OpenAI Chat Completions with tools, and any endpoint that speaks it.

A custom base URL covers OpenRouter, Groq, Together, Ollama, vLLM and LM Studio.
Every turn streams with `include_usage`, because the run budget needs real token
counts: an endpoint that returns no usage fails the turn rather than running
unmetered. Nothing provider-specific needs to round-trip (reasoning text some
compatible servers return must not be sent back), so the conversation is rebuilt
from the neutral messages each turn.
"""

import json
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any

import openai

from app.net import blocked_reason, safe_sdk_client
from app.runtime.model import (
    AssistantMessage,
    Message,
    ModelError,
    ModelRefused,
    ModelTimeout,
    ModelTurn,
    ModelUnavailable,
    ToolCall,
    ToolSpec,
    Usage,
    UserMessage,
    output_allowance,
)
from app.runtime.provider_errors import from_status, redact, retry_after

LABEL = "OpenAI"


def to_messages(system: str, messages: Sequence[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        if isinstance(m, UserMessage):
            out.append({"role": "user", "content": m.text})
        elif isinstance(m, AssistantMessage):
            msg: dict[str, Any] = {"role": "assistant", "content": m.text}
            if m.tool_calls:
                msg["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": json.dumps(c.args)},
                    }
                    for c in m.tool_calls
                ]
            out.append(msg)
        else:
            out.append({"role": "tool", "tool_call_id": m.call.id, "content": json.dumps(m.result)})
    return out


def to_tools(tools: Sequence[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {"name": t.name, "description": t.description, "parameters": t.parameters},
        }
        for t in tools
    ]


@dataclass
class _Call:
    id: str = ""
    name: str = ""
    arguments: list[str] = field(default_factory=list)


def _args(raw: str) -> dict[str, Any]:
    # Invalid or non-object JSON becomes {}: the tool then reports invalid_args to the
    # model, which can try again, instead of the whole run failing.
    try:
        value = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


async def collect_stream(chunks: AsyncIterator[Any], model: str, started: float) -> ModelTurn:
    text: list[str] = []
    calls: dict[int, _Call] = {}
    usage = None
    finish = None
    refusal = False
    ttft_ms = None
    served = model
    async for chunk in chunks:
        served = getattr(chunk, "model", None) or served
        if getattr(chunk, "usage", None) is not None:
            usage = chunk.usage
        for choice in chunk.choices or []:
            delta = choice.delta
            if choice.finish_reason:
                finish = choice.finish_reason
            if delta is None:
                continue
            if getattr(delta, "refusal", None):
                refusal = True
            if delta.content:
                if ttft_ms is None:
                    ttft_ms = round((perf_counter() - started) * 1000)
                text.append(delta.content)
            for tc in delta.tool_calls or []:
                if ttft_ms is None:
                    ttft_ms = round((perf_counter() - started) * 1000)
                call = calls.setdefault(tc.index or 0, _Call())
                if tc.id:
                    call.id = tc.id
                if tc.function is not None:
                    if tc.function.name:
                        call.name += tc.function.name
                    if tc.function.arguments:
                        call.arguments.append(tc.function.arguments)
    if refusal or finish == "content_filter":
        raise ModelRefused("The model declined this request (refusal or content filter).")
    if usage is None or not usage.prompt_tokens:
        raise ModelError(
            "The endpoint returned no token usage; Tracebase needs it to enforce the run"
            " budget (stream_options.include_usage)"
        )
    tool_calls = tuple(
        ToolCall(id=c.id or f"call_{i}", name=c.name, args=_args("".join(c.arguments)))
        for i, c in sorted(calls.items())
    )
    joined = "".join(text)
    if not tool_calls and not joined and finish != "length":
        raise ModelError("The model returned no content")
    details = getattr(usage, "prompt_tokens_details", None)
    cached = (getattr(details, "cached_tokens", 0) or 0) if details else 0
    return ModelTurn(
        text=None if tool_calls else joined,
        tool_calls=tool_calls,
        usage=Usage(
            input_tokens=max(0, usage.prompt_tokens - cached),
            # Includes reasoning tokens, which are billed as output.
            output_tokens=usage.completion_tokens or 0,
            cached_input_tokens=cached,
        ),
        model=served,
        ttft_ms=ttft_ms,
    )


def _detail(exc: openai.APIStatusError) -> str:
    body = exc.body
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
    return ""


class OpenAIModelClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str | None = None,
        max_retries: int = 2,
        allow_private: bool = False,
    ):
        self._key = api_key
        self._compatible = base_url is not None
        # W8 (K8): every connection is checked at connect time, so a base URL whose DNS
        # later points inside the network is refused (app/net.py).
        self._client = openai.AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            max_retries=max_retries,
            http_client=safe_sdk_client(allow_private=allow_private),
        )

    async def generate(
        self,
        *,
        model: str,
        system: str,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        remaining_tokens: int,
    ) -> ModelTurn:
        limit = output_allowance(system, messages, tools, remaining_tokens)
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": to_messages(system, messages),
            "stream": True,
            "stream_options": {"include_usage": True},
            # OpenAI's reasoning models take only max_completion_tokens; most compatible
            # servers still know only max_tokens.
            ("max_tokens" if self._compatible else "max_completion_tokens"): limit,
        }
        if tools:
            kwargs["tools"] = to_tools(tools)
        started = perf_counter()
        try:
            stream = await self._client.chat.completions.create(**kwargs)
            return await collect_stream(stream, model, started)
        except openai.APIStatusError as exc:
            raise from_status(
                LABEL,
                exc.status_code,
                _detail(exc),
                self._key,
                retry_after=retry_after(exc.response.headers),
            ) from None
        except openai.APITimeoutError:
            raise ModelTimeout("The OpenAI endpoint didn't answer before its timeout") from None
        except openai.APIConnectionError as exc:
            if reason := blocked_reason(exc):
                raise ModelUnavailable(f"Refused to call the OpenAI endpoint: {reason}") from None
            raise ModelError("Could not reach the OpenAI endpoint (connection failed)") from None
        except openai.OpenAIError as exc:
            detail = redact(str(exc), self._key)[:240]
            raise ModelError(f"OpenAI call failed: {detail}") from None
