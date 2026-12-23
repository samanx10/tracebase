"""Claude through Anthropic's Messages API, with the user's own key.

Streams every turn (time to first output, and no HTTP timeout on long answers),
then lets the SDK assemble the final message. The assistant's content blocks are
kept verbatim as provider content and sent back on the next turn, so thinking
blocks keep their signatures across tool calls and across a resumed checkpoint.
Conversion is pure and unit-tested; tests run the client against a local HTTP
server, never the real API.
"""

import json
from collections.abc import Sequence
from time import perf_counter
from typing import Any

import anthropic

from app.net import blocked_reason, safe_sdk_client
from app.runtime import codecs
from app.runtime.codecs import ProviderContent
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

KIND = "anthropic"
LABEL = "Anthropic"
codecs.register(KIND, codecs.json_codec(KIND))

# Fields the API accepts back for each block type; anything else is sent as returned.
_BLOCK_FIELDS = {
    "text": ("type", "text"),
    "tool_use": ("type", "id", "name", "input"),
    "thinking": ("type", "thinking", "signature"),
    "redacted_thinking": ("type", "data"),
}


def _block(raw: dict[str, Any]) -> dict[str, Any]:
    keep = _BLOCK_FIELDS.get(raw.get("type", ""))
    return {k: raw[k] for k in keep if k in raw} if keep else raw


def to_messages(messages: Sequence[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(role: str, content: list[dict[str, Any]]) -> None:
        # The API alternates roles: consecutive user content goes in one message,
        # which also keeps one turn's parallel tool results together.
        if out and out[-1]["role"] == role == "user":
            out[-1]["content"].extend(content)
        else:
            out.append({"role": role, "content": content})

    for m in messages:
        if isinstance(m, UserMessage):
            add("user", [{"type": "text", "text": m.text}])
        elif isinstance(m, AssistantMessage):
            pc = m.provider_content
            if isinstance(pc, ProviderContent) and pc.provider == KIND:
                add("assistant", [dict(b) for b in pc.data])
                continue
            blocks: list[dict[str, Any]] = [{"type": "text", "text": m.text}] if m.text else []
            blocks += [
                {"type": "tool_use", "id": c.id, "name": c.name, "input": c.args}
                for c in m.tool_calls
            ]
            add("assistant", blocks or [{"type": "text", "text": "(no output)"}])
        else:
            add(
                "user",
                [
                    {
                        "type": "tool_result",
                        "tool_use_id": m.call.id,
                        "content": json.dumps(m.result),
                        "is_error": "error" in m.result,
                    }
                ],
            )
    return out


def to_tools(tools: Sequence[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools
    ]


def usage_of(raw: Any) -> Usage:
    # input_tokens excludes cache reads and writes. Cache writes are billed as input
    # (at a premium the price table doesn't model); reads at the cached rate.
    written = getattr(raw, "cache_creation_input_tokens", 0) or 0
    return Usage(
        input_tokens=(raw.input_tokens or 0) + written,
        output_tokens=raw.output_tokens or 0,
        cached_input_tokens=getattr(raw, "cache_read_input_tokens", 0) or 0,
    )


def from_message(message: Any, model: str, ttft_ms: int | None = None) -> ModelTurn:
    if message.stop_reason == "refusal":
        raise ModelRefused("Claude declined this request (refusal).")
    blocks = [_block(b.model_dump(mode="json", exclude_none=True)) for b in message.content]
    calls = tuple(
        ToolCall(id=b["id"], name=b["name"], args=dict(b.get("input") or {}))
        for b in blocks
        if b["type"] == "tool_use"
    )
    text = None if calls else "".join(b["text"] for b in blocks if b["type"] == "text")
    if not calls and not text and message.stop_reason != "max_tokens":
        raise ModelError("Anthropic returned no content")
    return ModelTurn(
        text=text,
        tool_calls=calls,
        usage=usage_of(message.usage),
        model=message.model or model,
        provider_content=ProviderContent(KIND, blocks),
        ttft_ms=ttft_ms,
    )


def _detail(exc: anthropic.APIStatusError) -> str:
    body = exc.body
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
    return ""


class AnthropicModelClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str | None = None,
        max_retries: int = 2,
        allow_private: bool = False,
    ):
        self._key = api_key
        # W8 (K8): connections are checked at connect time (app/net.py).
        self._client = anthropic.AsyncAnthropic(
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
        max_tokens = output_allowance(system, messages, tools, remaining_tokens)
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": to_messages(messages),
        }
        if tools:
            kwargs["tools"] = to_tools(tools)
        started = perf_counter()
        ttft_ms = None
        try:
            async with self._client.messages.stream(**kwargs) as stream:
                async for event in stream:
                    if ttft_ms is None and _is_output(event):
                        ttft_ms = round((perf_counter() - started) * 1000)
                final = await stream.get_final_message()
        except anthropic.APIStatusError as exc:
            raise from_status(
                LABEL,
                exc.status_code,
                _detail(exc),
                self._key,
                retry_after=retry_after(exc.response.headers),
            ) from None
        except anthropic.APITimeoutError:
            raise ModelTimeout("Anthropic did not answer before the HTTP timeout") from None
        except anthropic.APIConnectionError as exc:
            if reason := blocked_reason(exc):
                raise ModelUnavailable(f"Refused to call Anthropic: {reason}") from None
            raise ModelError("Could not reach Anthropic (connection failed)") from None
        except anthropic.AnthropicError as exc:
            detail = redact(str(exc), self._key)[:240]
            raise ModelError(f"Anthropic call failed: {detail}") from None
        return from_message(final, model, ttft_ms)


def _is_output(event: Any) -> bool:
    """First visible output: text or a tool call, not thinking."""
    if event.type == "content_block_start":
        return event.content_block.type in ("text", "tool_use") and bool(
            getattr(event.content_block, "text", True)
        )
    if event.type == "content_block_delta":
        return event.delta.type in ("text_delta", "input_json_delta")
    return False
