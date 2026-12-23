"""Provider adapters against a local HTTP server: recorded-shape responses, no network.

Each test plays back the wire format the provider streams (Anthropic's Messages SSE
events, OpenAI's chat.completion.chunk lines) and checks what the adapter makes of
it, and what it sent.
"""

import asyncio
import json
from collections.abc import Sequence
from unittest.mock import AsyncMock, MagicMock

import httpx2
import pytest
from google.genai import types
from pytest_httpserver import HTTPServer

from app.runtime import checkpoint
from app.runtime.anthropic_model import AnthropicModelClient
from app.runtime.codecs import ProviderContent
from app.runtime.gemini_model import GeminiModelClient
from app.runtime.model import (
    AssistantMessage,
    ModelAuthError,
    ModelBadRequest,
    ModelError,
    ModelNotFound,
    ModelRateLimited,
    ModelRefused,
    ModelTurn,
    ToolCall,
    ToolResultMessage,
    ToolSpec,
    UserMessage,
)
from app.runtime.openai_model import OpenAIModelClient

KEY = "sk-test-0123456789abcdefSECRETwxyz"
SEARCH = ToolSpec("search_runbooks", "Search", {"type": "object", "properties": {}})
TICKET = [UserMessage("Ticket:\nVPN fails")]


def sse(events: Sequence[tuple[str | None, dict | str]]) -> str:
    out = []
    for name, data in events:
        payload = data if isinstance(data, str) else json.dumps(data)
        out.append((f"event: {name}\n" if name else "") + f"data: {payload}\n\n")
    return "".join(out)


def generate(client, **kw) -> ModelTurn:
    args = {"model": "m", "system": "sys", "messages": TICKET, "tools": [SEARCH]}
    args.update(kw)
    args.setdefault("remaining_tokens", 4000)
    return asyncio.run(client.generate(**args))


# ---------------------------------------------------------------- Anthropic


def anthropic_stream(blocks: list[dict], stop: str, usage: dict | None = None) -> str:
    events: list[tuple[str | None, dict | str]] = [
        (
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-haiku-5-5",
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": usage
                    or {
                        "input_tokens": 40,
                        "output_tokens": 1,
                        "cache_read_input_tokens": 8,
                        "cache_creation_input_tokens": 2,
                    },
                },
            },
        )
    ]
    for i, block in enumerate(blocks):
        start = dict(block)
        deltas: list[dict] = []
        if block["type"] == "text":
            start["text"] = ""
            deltas = [{"type": "text_delta", "text": block["text"]}]
        elif block["type"] == "thinking":
            start.update(thinking="", signature="")
            deltas = [
                {"type": "thinking_delta", "thinking": block["thinking"]},
                {"type": "signature_delta", "signature": block["signature"]},
            ]
        elif block["type"] == "tool_use":
            start["input"] = {}
            raw = json.dumps(block["input"])
            deltas = [
                {"type": "input_json_delta", "partial_json": raw[: len(raw) // 2]},
                {"type": "input_json_delta", "partial_json": raw[len(raw) // 2 :]},
            ]
        events.append(
            (
                "content_block_start",
                {"type": "content_block_start", "index": i, "content_block": start},
            )
        )
        for delta in deltas:
            events.append(
                ("content_block_delta", {"type": "content_block_delta", "index": i, "delta": delta})
            )
        events.append(("content_block_stop", {"type": "content_block_stop", "index": i}))
    events.append(
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop, "stop_sequence": None},
                "usage": {"output_tokens": 25},
            },
        )
    )
    events.append(("message_stop", {"type": "message_stop"}))
    return sse(events)


THINKING = {"type": "thinking", "thinking": "Search first.", "signature": "c2lnbmF0dXJl"}
TWO_CALLS = [
    THINKING,
    {"type": "tool_use", "id": "toolu_1", "name": "search_runbooks", "input": {"query": "vpn"}},
    {"type": "tool_use", "id": "toolu_2", "name": "search_runbooks", "input": {"query": "auth"}},
]


def anthropic(httpserver: HTTPServer) -> AnthropicModelClient:
    return AnthropicModelClient(
        KEY, base_url=httpserver.url_for(""), max_retries=0, allow_private=True
    )


def test_anthropic_parallel_tool_calls_usage_and_signed_thinking_round_trip(httpserver):
    httpserver.expect_ordered_request("/v1/messages", method="POST").respond_with_data(
        anthropic_stream(TWO_CALLS, "tool_use"), content_type="text/event-stream"
    )
    httpserver.expect_ordered_request("/v1/messages", method="POST").respond_with_data(
        anthropic_stream([{"type": "text", "text": "done"}], "end_turn"),
        content_type="text/event-stream",
    )
    client = anthropic(httpserver)
    turn = generate(client, model="claude-haiku-5-5")
    assert [(c.id, c.args) for c in turn.tool_calls] == [
        ("toolu_1", {"query": "vpn"}),
        ("toolu_2", {"query": "auth"}),
    ]
    assert turn.text is None and turn.ttft_ms is not None
    # input excludes cache reads; cache writes count as input.
    assert (turn.usage.input_tokens, turn.usage.cached_input_tokens) == (42, 8)
    assert turn.usage.output_tokens == 25

    # Through a checkpoint (as after a worker restart), then back to the API.
    history = [*TICKET, turn.as_message()] + [
        ToolResultMessage(c, {"results": []}) for c in turn.tool_calls
    ]
    restored = checkpoint.decode(json.loads(json.dumps(checkpoint.encode(history))))
    assert isinstance(restored[1], AssistantMessage)
    assert restored[1].provider_content == turn.provider_content
    final = generate(client, model="claude-haiku-5-5", messages=restored)
    assert final.text == "done"

    first, second = (entry[0].get_json() for entry in httpserver.log)
    assert first["max_tokens"] > 0 and first["tools"][0]["input_schema"] == SEARCH.parameters
    assistant, results = second["messages"][1:]
    assert assistant["content"][0] == THINKING  # signature sent back verbatim
    # Parallel results go back together, in one user message.
    assert [b["tool_use_id"] for b in results["content"]] == ["toolu_1", "toolu_2"]
    assert len(second["messages"]) == 3


def test_anthropic_refusal_is_a_model_refusal(httpserver):
    httpserver.expect_request("/v1/messages").respond_with_data(
        anthropic_stream([], "refusal"), content_type="text/event-stream"
    )
    with pytest.raises(ModelRefused):
        generate(anthropic(httpserver))


@pytest.mark.parametrize(
    "status,error",
    [
        (401, ModelAuthError),
        (429, ModelRateLimited),
        (404, ModelNotFound),
        (400, ModelBadRequest),
        (500, ModelError),
    ],
)
def test_anthropic_errors_map_and_never_echo_the_key(httpserver, status, error):
    body = {"type": "error", "error": {"type": "x", "message": f"bad key {KEY} for model m"}}
    httpserver.expect_request("/v1/messages").respond_with_json(body, status=status)
    with pytest.raises(error) as info:
        generate(anthropic(httpserver))
    assert KEY not in str(info.value) and KEY[:8] not in str(info.value)
    # Raised `from None`: the SDK exception (which holds the request) isn't chained.
    assert info.value.__cause__ is None and info.value.__suppress_context__


# ---------------------------------------------------------------- OpenAI-compatible


def chunk(delta: dict | None = None, finish: str | None = None, usage: dict | None = None) -> dict:
    choices = [] if delta is None else [{"index": 0, "delta": delta, "finish_reason": finish}]
    return {
        "id": "c1",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "gpt-5-mini-2026",
        "choices": choices,
        "usage": usage,
    }


def openai_stream(*chunks: dict) -> str:
    return sse([(None, c) for c in chunks] + [(None, "[DONE]")])


USAGE = {
    "prompt_tokens": 50,
    "completion_tokens": 12,
    "total_tokens": 62,
    "prompt_tokens_details": {"cached_tokens": 10},
}


def call_delta(index: int, *, id: str | None = None, name: str | None = None, args: str = ""):
    fn: dict = {"arguments": args}
    if name:
        fn["name"] = name
    tc: dict = {"index": index, "function": fn}
    if id:
        tc.update(id=id, type="function")
    return {"tool_calls": [tc]}


def test_openai_assembles_parallel_tool_calls_and_usage(httpserver):
    httpserver.expect_request("/v1/chat/completions", method="POST").respond_with_data(
        openai_stream(
            chunk({"role": "assistant", **call_delta(0, id="call_a", name="search_runbooks")}),
            chunk(call_delta(0, args='{"query":')),
            chunk(call_delta(1, id="call_b", name="search_runbooks", args='{"query":"x"}')),
            chunk(call_delta(0, args='"vpn"}')),
            chunk({}, finish="tool_calls"),
            chunk(usage=USAGE),
        ),
        content_type="text/event-stream",
    )
    client = OpenAIModelClient(
        KEY, base_url=httpserver.url_for("/v1"), max_retries=0, allow_private=True
    )
    client._compatible = False  # as for api.openai.com, which has no custom base URL
    turn = generate(client, model="gpt-5-mini")
    assert [(c.id, c.name, c.args) for c in turn.tool_calls] == [
        ("call_a", "search_runbooks", {"query": "vpn"}),
        ("call_b", "search_runbooks", {"query": "x"}),
    ]
    assert (turn.usage.input_tokens, turn.usage.cached_input_tokens) == (40, 10)
    assert turn.usage.output_tokens == 12 and turn.model == "gpt-5-mini-2026"
    sent = httpserver.log[0][0].get_json()
    # api.openai.com: reasoning models need max_completion_tokens.
    assert "max_completion_tokens" in sent and "max_tokens" not in sent
    assert sent["stream_options"] == {"include_usage": True}
    assert sent["messages"][0] == {"role": "system", "content": "sys"}


def test_openai_compatible_endpoint_round_trips_tool_results(httpserver):
    httpserver.expect_request("/v1/chat/completions").respond_with_data(
        openai_stream(chunk({"content": "{}"}), chunk({}, "stop"), chunk(usage=USAGE)),
        content_type="text/event-stream",
    )
    client = OpenAIModelClient(
        KEY, base_url=httpserver.url_for("/v1"), max_retries=0, allow_private=True
    )
    call = ToolCall("call_a", "search_runbooks", {"query": "vpn"})
    history = [*TICKET, AssistantMessage(None, (call,)), ToolResultMessage(call, {"ok": 1})]
    assert generate(client, messages=history).text == "{}"
    sent = httpserver.log[0][0].get_json()
    assert "max_tokens" in sent and "max_completion_tokens" not in sent
    assistant, tool = sent["messages"][2:]
    assert assistant["tool_calls"][0]["function"] == {
        "name": "search_runbooks",
        "arguments": '{"query": "vpn"}',
    }
    assert tool == {"role": "tool", "tool_call_id": "call_a", "content": '{"ok": 1}'}


def test_openai_without_usage_fails_instead_of_running_unmetered(httpserver):
    httpserver.expect_request("/v1/chat/completions").respond_with_data(
        openai_stream(chunk({"content": "hi"}), chunk({}, "stop")),
        content_type="text/event-stream",
    )
    client = OpenAIModelClient(
        KEY, base_url=httpserver.url_for("/v1"), max_retries=0, allow_private=True
    )
    with pytest.raises(ModelError, match="no token usage"):
        generate(client)


def test_openai_content_filter_is_a_refusal(httpserver):
    httpserver.expect_request("/v1/chat/completions").respond_with_data(
        openai_stream(chunk({}, "content_filter"), chunk(usage=USAGE)),
        content_type="text/event-stream",
    )
    client = OpenAIModelClient(
        KEY, base_url=httpserver.url_for("/v1"), max_retries=0, allow_private=True
    )
    with pytest.raises(ModelRefused):
        generate(client)


def test_openai_auth_error_never_echoes_the_masked_key(httpserver):
    masked = f"{KEY[:8]}***{KEY[-4:]}"
    body = {"error": {"message": f"Incorrect API key provided: {masked}.", "type": "x"}}
    httpserver.expect_request("/v1/chat/completions").respond_with_json(body, status=401)
    client = OpenAIModelClient(
        KEY, base_url=httpserver.url_for("/v1"), max_retries=0, allow_private=True
    )
    with pytest.raises(ModelAuthError) as info:
        generate(client)
    assert masked not in str(info.value) and KEY[-4:] not in str(info.value)


# ---------------------------------------------------------------- Gemini API (AI Studio)


def test_gemini_api_key_client_counts_contents_and_estimates_the_rest(monkeypatch):
    sdk = MagicMock()
    made = {}

    def fake_client(**kw):
        made.update(kw)
        return sdk

    monkeypatch.setattr("app.runtime.gemini_model.genai.Client", fake_client)
    sdk.aio.models.count_tokens = AsyncMock(return_value=types.CountTokensResponse(total_tokens=5))

    async def stream():
        yield types.GenerateContentResponse(
            candidates=[types.Candidate(content=types.Content(parts=[types.Part(text="ok")]))],
            usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=9),
        )

    sdk.aio.models.generate_content_stream = AsyncMock(return_value=stream())
    client = GeminiModelClient(api_key=KEY)
    turn = generate(client, model="gemini-3.5-flash")
    assert made["api_key"] == KEY and turn.text == "ok"
    # AI Studio calls go through the connect-time address check (app/net.py).
    assert isinstance(made["http_options"].httpx_async_client, httpx2.AsyncClient)
    # The Gemini API counts contents only: no system instruction or tools in the call.
    assert "config" not in sdk.aio.models.count_tokens.call_args.kwargs
    config = sdk.aio.models.generate_content_stream.call_args.kwargs["config"]
    assert 0 < config.max_output_tokens < 4000 - 5


def test_gemini_safety_block_is_a_refusal():
    from app.runtime.gemini_model import from_response

    blocked = types.GenerateContentResponse(
        candidates=[types.Candidate(finish_reason=types.FinishReason.SAFETY)]
    )
    with pytest.raises(ModelRefused):
        from_response(blocked, "gemini-x")


def test_provider_content_kinds_are_preserved_by_checkpoints():
    blocks = [THINKING, {"type": "text", "text": "hi"}]
    msg = AssistantMessage("hi", (), ProviderContent("anthropic", blocks))
    encoded = checkpoint.encode([msg])
    assert encoded[0]["provider"] == {"kind": "anthropic", "content": blocks}
    gemini = types.Content(role="model", parts=[types.Part(text="x", thought_signature=b"\x01")])
    stored = checkpoint.encode([AssistantMessage("x", (), gemini)])
    assert stored[0]["provider"]["kind"] == "gemini"
    back = checkpoint.decode(json.loads(json.dumps(stored)))[0]
    assert isinstance(back, AssistantMessage) and back.provider_content == gemini
