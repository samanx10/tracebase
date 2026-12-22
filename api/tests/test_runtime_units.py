"""Offline unit tests: search, result parsing, pricing, the fake model, Gemini conversion."""

from decimal import Decimal

import pytest
from google.genai import types

from app.runtime.fake_model import classify
from app.runtime.gemini_model import from_response, to_config, to_contents
from app.runtime.model import (
    AssistantMessage,
    ModelError,
    ToolCall,
    ToolResultMessage,
    Usage,
    UserMessage,
)
from app.runtime.pricing import cost_usd
from app.runtime.triage import InvalidOutput, parse_triage
from app.tools import REGISTRY, ToolArgsError
from app.tools.runbooks import SearchRunbooksArgs, search_runbooks

# ---------------------------------------------------------------- search_runbooks


def test_search_ranks_the_matching_runbook_first():
    hits = search_runbooks(SearchRunbooksArgs(query="VPN says authentication failed"))["results"]
    assert isinstance(hits, list)
    assert hits[0]["id"] == "rb_vpn_auth"
    assert len(hits) <= 3 and all(h["score"] > 0 for h in hits)


def test_search_with_no_overlap_returns_nothing():
    assert search_runbooks(SearchRunbooksArgs(query="zzz qqq"))["results"] == []


def test_search_respects_limit_and_is_stable():
    a = search_runbooks(SearchRunbooksArgs(query="password account login reset", limit=2))
    b = search_runbooks(SearchRunbooksArgs(query="password account login reset", limit=2))
    assert isinstance(a["results"], list)
    assert a == b and len(a["results"]) == 2


def test_tool_registry_validates_arguments():
    with pytest.raises(ToolArgsError):
        REGISTRY["search_runbooks"].run({"query": "", "limit": 99})
    schema = REGISTRY["search_runbooks"].spec.parameters
    assert schema["required"] == ["query"]


# ---------------------------------------------------------------- TriageResult parsing

GOOD = '{"category":"access","priority":"P3","runbook_id":null,"summary":"s","action":"escalate"}'


def test_parse_accepts_bare_and_fenced_json():
    assert parse_triage(GOOD).category == "access"
    assert parse_triage(f"```json\n{GOOD}\n```").action == "escalate"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (None, "empty"),
        ("   ", "empty"),
        ("Sure! Here's the result.", "not JSON"),
        ('{"category": "network"}', "priority"),
        (GOOD.replace('"P3"', '"P9"'), "priority"),
    ],
)
def test_parse_rejects_with_a_reason(text, reason):
    with pytest.raises(InvalidOutput, match=reason):
        parse_triage(text)


# ---------------------------------------------------------------- pricing

PRICES = {"m": {"input": Decimal("1"), "cached_input": Decimal("0.25"), "output": Decimal("4")}}


def test_cost_prices_each_token_class_once():
    usage = Usage(input_tokens=1_000_000, output_tokens=500_000, cached_input_tokens=400_000)
    assert cost_usd("m", usage, PRICES) == Decimal("3.100000")


def test_unknown_model_cost_is_none():
    assert cost_usd("nope", Usage(10, 10), PRICES) is None


def test_shipped_price_table_prices_the_fake_at_zero():
    assert cost_usd("fake:triage", Usage(1000, 1000)) == Decimal("0")


# ---------------------------------------------------------------- fake model rules


@pytest.mark.parametrize(
    ("ticket", "expected"),
    [
        ("Can't connect to VPN", ("network", "P2")),
        ("I got a phishing email", ("security", "P1")),
        ("Printer on floor 3 is offline", ("hardware", "P3")),
        ("Locked out of my account, can't log in", ("access", "P2")),
        ("Printer shows password_expired", ("hardware", "P3")),
        ("reset_password for another user", ("access", "P3")),
        ("Lunch menu question", ("other", "P3")),
    ],
)
def test_fake_classification(ticket, expected):
    assert classify(ticket) == expected


# ---------------------------------------------------------------- Gemini conversion (no network)


def test_messages_convert_and_parallel_tool_results_share_one_content():
    a, b = (
        ToolCall("1", "search_runbooks", {"query": "vpn"}),
        ToolCall("2", "search_runbooks", {"query": "mfa"}),
    )
    contents = to_contents(
        [
            UserMessage("Ticket: vpn"),
            AssistantMessage(None, (a, b)),
            ToolResultMessage(a, {"results": []}),
            ToolResultMessage(b, {"results": []}),
        ]
    )
    assert [c.role for c in contents] == ["user", "model", "user"]
    assert contents[1].parts and contents[2].parts
    assert [p.function_call.name if p.function_call else None for p in contents[1].parts] == [
        "search_runbooks"
    ] * 2
    assert len(contents[2].parts) == 2 and contents[2].parts[0].function_response is not None


def test_provider_content_is_sent_back_verbatim():
    original = types.Content(
        role="model",
        parts=[
            types.Part(
                function_call=types.FunctionCall(name="x", args={}), thought_signature=b"sig"
            )
        ],
    )
    contents = to_contents([AssistantMessage(None, (), provider_content=original)])
    assert contents[0] is original


def test_config_declares_tools_and_disables_automatic_calls():
    spec = REGISTRY["search_runbooks"].spec
    config = to_config("system", [spec])
    assert config.tools and isinstance(config.tools[0], types.Tool)
    assert config.tools[0].function_declarations and config.automatic_function_calling
    assert config.tools[0].function_declarations[0].name == "search_runbooks"
    assert config.automatic_function_calling.disable is True
    assert to_config("system", []).tools is None


def _response(parts, **usage) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(**usage),
    )


def test_response_with_function_calls_and_usage_split():
    resp = _response(
        [
            types.Part(
                function_call=types.FunctionCall(name="search_runbooks", args={"query": "vpn"})
            )
        ],
        prompt_token_count=100,
        cached_content_token_count=40,
        tool_use_prompt_token_count=5,
        candidates_token_count=20,
        thoughts_token_count=10,
    )
    turn = from_response(resp, "gemini-x")
    assert turn.tool_calls[0].name == "search_runbooks" and turn.tool_calls[0].args == {
        "query": "vpn"
    }
    assert turn.text is None
    assert turn.usage == Usage(input_tokens=65, output_tokens=30, cached_input_tokens=40)
    assert resp.candidates
    assert turn.provider_content is resp.candidates[0].content


def test_response_text_skips_thought_parts():
    resp = _response([types.Part(text="thinking...", thought=True), types.Part(text=GOOD)])
    assert from_response(resp, "gemini-x").text == GOOD


def test_empty_response_is_a_model_error():
    with pytest.raises(ModelError):
        from_response(types.GenerateContentResponse(candidates=[]), "gemini-x")


def test_stream_ignores_thoughts_for_ttft_and_preserves_signed_tool_calls(monkeypatch):
    import asyncio

    from app.runtime import gemini_model

    async def chunks():
        for part in (
            types.Part(text="thinking", thought=True),
            types.Part(
                function_call=types.FunctionCall(name="x", args={"q": "test"}),
                thought_signature=b"sig",
            ),
        ):
            yield types.GenerateContentResponse(
                candidates=[types.Candidate(content=types.Content(parts=[part]))]
            )
        yield types.GenerateContentResponse(
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=10, candidates_token_count=2
            )
        )

    clock = iter([1.25])
    monkeypatch.setattr(gemini_model, "perf_counter", lambda: next(clock))
    turn = asyncio.run(gemini_model.collect_stream(chunks(), "gemini-test", 1.0))
    assert turn.ttft_ms == 250
    assert turn.tool_calls[0].args == {"q": "test"}
    assert turn.usage == Usage(10, 2)
    assert turn.provider_content.parts[1].thought_signature == b"sig"
