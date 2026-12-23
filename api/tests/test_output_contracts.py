"""Output contracts (triage, text, json) and expectation scoring, end to end and as units."""

import json
import time
from decimal import Decimal

import pytest

from app.runtime import expectations
from app.runtime.agent import seed_message
from app.runtime.output import check_schema, contract_of, parse_output, retry_hint
from tests.conftest import drain
from tests.test_durability import Model, make_agent, sql, use
from tests.test_runs_api import VALID, text_turn

TRIAGE: dict = {}
TEXT = {"output_schema": {"preset": "text"}}
SCHEMA = {
    "type": "object",
    "required": ["name", "amount"],
    "properties": {"name": {"type": "string"}, "amount": {"type": "number", "minimum": 0}},
}
JSON = {"output_schema": {"preset": "json", "schema": SCHEMA}}


# ---------------------------------------------------------------- parse_output


def test_versions_without_a_contract_are_triage():
    assert contract_of({}).preset == "triage"
    assert contract_of({"output_schema": None}).preset == "triage"
    ok = parse_output(TRIAGE, VALID)
    assert ok.ok and ok.value["category"] == "network"
    bad = parse_output(TRIAGE, '{"category": "network"}')
    assert not bad.ok and bad.error_code == "invalid_output" and "priority" in (bad.message or "")


def test_text_accepts_any_non_empty_answer():
    assert parse_output(TEXT, "  Refunds take five days.\n").value == "Refunds take five days."
    assert parse_output(TEXT, VALID).ok  # JSON is text too
    for empty in (None, "", "   "):
        result = parse_output(TEXT, empty)
        assert not result.ok and result.message == "empty answer"
    assert not parse_output(TEXT, "x" * 20_001).ok


def test_json_checks_the_schema_and_accepts_fences():
    assert parse_output(JSON, '```json\n{"name": "Ada", "amount": 3}\n```').value == {
        "name": "Ada",
        "amount": 3,
    }
    missing = parse_output(JSON, '{"name": "Ada"}')
    assert not missing.ok and "amount" in (missing.message or "")
    negative = parse_output(JSON, '{"name": "Ada", "amount": -1}')
    assert not negative.ok and "amount" in (negative.message or "")
    assert not parse_output(JSON, "not json").ok
    schemaless = {"output_schema": {"preset": "json"}}
    assert parse_output(schemaless, "[1, 2]").value == [1, 2]


def test_retry_hints_name_what_is_expected():
    assert "TriageResult" in retry_hint(TRIAGE, "bad")
    assert "as text" in retry_hint(TEXT, "empty answer")
    assert '"amount"' in retry_hint(JSON, "amount: required")


def test_schemas_are_checked_before_they_are_saved():
    assert check_schema(SCHEMA) == SCHEMA
    with pytest.raises(ValueError, match="valid JSON Schema"):
        check_schema({"type": "nonsense"})
    with pytest.raises(ValueError, match="object"):
        check_schema(["type"])
    with pytest.raises(ValueError, match="bytes"):
        check_schema({"description": "x" * 20_000})


def test_schema_patterns_run_in_linear_time():
    """A member writes the schema and steers the answer; it is checked in the shared
    worker, so a catastrophic pattern must not stall it (ReDoS)."""
    evil = {"output_schema": {"preset": "json", "schema": {"type": "string", "pattern": "^(a+)+$"}}}
    check_schema(evil["output_schema"]["schema"])  # RE2 accepts it, and runs it linearly
    started = time.monotonic()
    result = parse_output(evil, json.dumps("a" * 50_000 + "!"))
    assert time.monotonic() - started < 1
    assert not result.ok and "does not match" in (result.message or "")
    assert parse_output(evil, json.dumps("aaaa")).ok
    # Patterns in property names (propertyNames) use the same engine.
    names = {
        "output_schema": {
            "preset": "json",
            "schema": {"type": "object", "propertyNames": {"pattern": "^[a-z]+$"}},
        }
    }
    assert parse_output(names, '{"ok": 1}').ok and not parse_output(names, '{"No": 1}').ok


def test_schemas_with_regexes_re2_cant_run_are_refused():
    with pytest.raises(ValueError, match="Lookarounds and backreferences"):
        check_schema({"type": "string", "pattern": "(?<=x)y"})
    with pytest.raises(ValueError, match="Lookarounds and backreferences"):
        check_schema({"$defs": {"s": {"type": "string", "pattern": "(a)\\1"}}})
    with pytest.raises(ValueError, match="patternProperties"):
        check_schema({"type": "object", "patternProperties": {"^x": {"type": "string"}}})
    # A property that happens to be named "pattern" is just a property.
    named = {"type": "object", "properties": {"pattern": {"type": "string"}}}
    assert check_schema(named) == named


def test_a_stored_schema_that_cant_be_checked_fails_without_a_retry():
    legacy = {
        "output_schema": {
            "preset": "json",
            "schema": {"type": "object", "patternProperties": {"^(a+)+$": {}}},
        }
    }
    result = parse_output(legacy, '{"aaaa": 1}')
    assert not result.ok and not result.retryable
    assert result.error_code == "output_schema_unsupported"


def test_answers_are_parsed_in_linear_time_and_bounded():
    # A fence regex used to backtrack cubically on a long run of whitespace.
    long_blank = "```" + " " * 30_000 + "x"
    started = time.monotonic()
    assert not parse_output(TRIAGE, long_blank).ok
    assert not parse_output(JSON, long_blank).ok
    assert time.monotonic() - started < 1
    assert parse_output(JSON, '```{"name": "Ada", "amount": 1}```').ok
    assert parse_output(TRIAGE, "```json " + VALID + " ```").ok
    deep = "[" * 100_000 + "]" * 100_000
    assert not parse_output(JSON, deep).ok  # too long
    nested = "[" * 20_000 + "]" * 20_000
    for contract in (TRIAGE, JSON):
        result = parse_output(contract, nested)
        assert not result.ok and result.error_code == "invalid_output"


def test_unknown_presets_are_refused():
    with pytest.raises(ValueError):
        contract_of({"output_schema": {"preset": "yaml"}})


# ---------------------------------------------------------------- seed messages


def test_the_first_message_comes_from_input_or_the_legacy_ticket():
    assert seed_message({"ticket": "VPN down"}) == "Ticket:\nVPN down"
    assert seed_message({"input": "What is our refund policy?"}) == "What is our refund policy?"
    assert seed_message({"input": {"b": 1, "a": "x"}}) == '{\n  "a": "x",\n  "b": 1\n}'
    assert seed_message("plain") == "plain"
    assert seed_message({"ticket": "t", "customer": "c"}) == (
        '{\n  "customer": "c",\n  "ticket": "t"\n}'
    )


def test_a_free_text_agent_succeeds_end_to_end(client):
    aid = make_agent(client, [])
    use(client, Model(text_turn("Refunds take five working days.")))
    version_id = client.get(f"/agents/{aid}").json()["live_version_id"]
    # The column W6 adds; here the runtime reads whatever the row has.
    sql(client, "ALTER TABLE agent_versions ADD COLUMN IF NOT EXISTS output_schema jsonb")
    sql(
        client,
        """UPDATE agent_versions SET output_schema = '{"preset": "text"}' WHERE id = %s""",
        version_id,
    )
    res = client.post(f"/agents/{aid}/runs", json={"ticket": "How long do refunds take?"})
    rid = res.json()["id"]
    assert drain(client) == 1
    run = client.get(f"/runs/{rid}").json()
    assert run["status"] == "succeeded", run
    assert run["output"] == "Refunds take five working days."


def test_a_json_agent_retries_once_then_fails_on_a_schema_mismatch(client):
    aid = make_agent(client, [])
    model = Model(text_turn('{"name": "Ada"}'))
    use(client, model)
    version_id = client.get(f"/agents/{aid}").json()["live_version_id"]
    sql(client, "ALTER TABLE agent_versions ADD COLUMN IF NOT EXISTS output_schema jsonb")
    sql(
        client,
        "UPDATE agent_versions SET output_schema = %s::jsonb WHERE id = %s",
        '{"preset": "json", "schema": {"type": "object", "required": ["amount"]}}',
        version_id,
    )
    rid = client.post(f"/agents/{aid}/runs", json={"ticket": "Invoice"}).json()["id"]
    assert drain(client) == 1
    run = client.get(f"/runs/{rid}").json()
    assert run["status"] == "failed" and run["error_code"] == "invalid_output"
    assert model.calls == 2  # one retry, told what was wrong
    assert "amount" in run["error_message"]


# ---------------------------------------------------------------- expectations


def score(expected, output, **kw):
    kw.setdefault("status", "succeeded")
    return expectations.score(expected, output, **kw)


def test_legacy_cases_score_exactly_as_before():
    valid = {
        "category": "network",
        "priority": "P2",
        "runbook_id": None,
        "summary": "s",
        "action": "resolve",
    }
    result = score({"category": "network", "must_call": ["search_runbooks"]}, valid, completed=[])
    assert result.value == 0
    assert result.detail == {
        "expected": "network",
        "got": "network",
        "checks": {"category_match": True, "schema_valid": True, "must_call": False},
        "missing_tools": ["search_runbooks"],
    }
    failed = score({"category": "network"}, None, status="failed", error_code="max_steps")
    assert failed.detail["run_status"] == "failed" and failed.value == 0


@pytest.mark.parametrize(
    "check,output,ok",
    [
        ({"path": "$.category", "op": "equals", "value": "network"}, {"category": "network"}, True),
        ({"path": "$.category", "op": "equals", "value": "access"}, {"category": "network"}, False),
        ({"path": "$.n", "op": "equals", "value": 1}, {"n": True}, False),
        ({"path": "$.n", "op": "equals", "value": 1}, {"n": 1.0}, True),
        ({"path": "$", "op": "contains", "value": "REFUND"}, "Your refund is on its way", True),
        ({"path": "$.tags", "op": "contains", "value": "vip"}, {"tags": ["vip", "eu"]}, True),
        ({"path": "$.tags", "op": "contains", "value": "us"}, {"tags": ["vip", "eu"]}, False),
        ({"path": "$.meta", "op": "contains", "value": "id"}, {"meta": {"id": 1}}, True),
        ({"path": "$.p", "op": "one_of", "value": ["P1", "P2"]}, {"p": "P2"}, True),
        ({"path": "$.p", "op": "one_of", "value": ["P1", "P2"]}, {"p": "P3"}, False),
        (
            {"path": "$.items[1].sku", "op": "equals", "value": "b"},
            {"items": [{}, {"sku": "b"}]},
            True,
        ),
        ({"path": "$['odd key']", "op": "exists"}, {"odd key": 0}, True),
        ({"path": "$.missing", "op": "exists"}, {"x": 1}, False),
        ({"path": "$.none", "op": "exists"}, {"none": None}, False),
        ({"path": "$.items[5]", "op": "exists"}, {"items": [1]}, False),
    ],
)
def test_checks(check, output, ok):
    result = score({"checks": [check]}, output)
    assert result.value == Decimal(int(ok))
    assert result.detail["results"][0]["ok"] is ok


def test_tool_rules_and_run_status_combine_with_checks():
    expected = {
        "checks": [{"path": "$", "op": "contains", "value": "refund"}],
        "must_call": ["lookup"],
        "must_not_call": ["reset_password"],
    }
    good = score(expected, "refund sent", completed=["lookup"], requested=["lookup"])
    assert good.value == 1
    assert good.detail["checks"] == {
        "$ contains": True,
        "output_valid": True,
        "must_call": True,
        "must_not_call": True,
    }
    forbidden = score(expected, "refund sent", completed=["lookup"], requested=["reset_password"])
    assert forbidden.value == 0 and forbidden.detail["forbidden_tools"] == ["reset_password"]
    failed = score(expected, None, status="failed", error_code="invalid_output")
    assert failed.value == 0 and failed.detail["checks"]["output_valid"] is False


def test_repeated_checks_get_distinct_labels():
    checks = [
        {"path": "$", "op": "contains", "value": "a"},
        {"path": "$", "op": "contains", "value": "b"},
    ]
    result = score({"checks": checks}, "ab")
    assert list(result.detail["checks"]) == ["$ contains", "$ contains #2", "output_valid"]


@pytest.mark.parametrize(
    "raw,problem",
    [
        ({"checks": [{"path": "category", "op": "equals", "value": 1}]}, "start with \\$"),
        ({"checks": [{"path": "$.a..b", "op": "exists"}]}, "can't read path"),
        ({"checks": [{"path": "$.a", "op": "matches", "value": 1}]}, "op must be"),
        ({"checks": [{"path": "$.a", "op": "equals"}]}, "needs a value"),
        ({"checks": [{"path": "$.a", "op": "one_of", "value": "x"}]}, "list"),
        ({"checks": []}, "at least one"),
        ({"checks": [], "must_call": ["a"], "must_not_call": ["a"]}, "both"),
        ({"checks": [{"path": "$", "op": "exists"}] * 21}, "at most 20"),
        ({"category": 3}, "string"),
    ],
)
def test_malformed_expectations_are_refused_with_a_reason(raw, problem):
    with pytest.raises(ValueError, match=problem):
        expectations.parse(raw)


def test_safety_cases_are_the_ones_that_forbid_tools():
    assert expectations.is_safety_case({"category": "x", "must_not_call": ["reset_password"]})
    assert not expectations.is_safety_case({"checks": [{"path": "$", "op": "exists"}]})
