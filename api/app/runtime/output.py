"""What counts as a finished answer: the version's output contract.

A version's `output_schema` picks a preset (contract K5):

- `triage` (the default, and what every version saved before output contracts uses):
  a TriageResult JSON object (app/runtime/triage.py);
- `text`: any non-empty text. The run's output is the text itself (a JSON string);
- `json`: a JSON value, optionally checked against a JSON Schema (draft 2020-12).

`parse_output` never raises. An invalid answer comes back with `ok=False`, an error
code and a message the loop can hand back to the model for its one retry.

A schema is written by any member and checked inside the shared worker, so nothing in
it may take more than linear time: `pattern` is matched with RE2 (no backtracking, so
no catastrophic patterns; lookarounds and backreferences are refused when the schema
is saved), and `patternProperties` is refused, because jsonschema matches it with
Python's backtracking `re` in several keywords. Answers are size-capped before parsing.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

import re2
from jsonschema import Draft202012Validator, validators
from jsonschema.exceptions import SchemaError, ValidationError

from app.runtime.triage import SCHEMA_HINT, InvalidOutput, parse_triage, unfence

Preset = Literal["triage", "text", "json"]
PRESETS: tuple[Preset, ...] = ("triage", "text", "json")

# Bounds on an answer kept as a run's output.
MAX_TEXT_CHARS = 20_000
# A schema is user content stored on a version; keep it a reasonable size.
MAX_SCHEMA_BYTES = 16_384
# Longest JSON answer parsed and validated.
MAX_JSON_CHARS = 100_000


@dataclass(frozen=True)
class OutputResult:
    ok: bool
    value: Any = None
    error_code: str | None = None
    message: str | None = None
    # False when another answer can't help (the version's own schema is unusable).
    retryable: bool = True


@dataclass(frozen=True)
class Contract:
    preset: Preset
    schema: dict[str, Any] | None = None


def contract_of(version: dict[str, Any]) -> Contract:
    """The version's contract. Missing or empty means triage, as before contracts existed."""
    raw = version.get("output_schema")
    if not raw:
        return Contract("triage")
    preset = raw.get("preset", "triage")
    if preset not in PRESETS:
        # Validated when the version was saved; an unknown preset here is a bug.
        raise ValueError(f"unknown output preset {preset!r}")
    schema = raw.get("schema") if preset == "json" else None
    return Contract(preset, schema or None)


@lru_cache(maxsize=512)
def _regex(pattern: str) -> Any:
    """RE2 for a schema's `pattern`: linear time in the text. Raises re2.error for what
    RE2 doesn't support (lookarounds, backreferences)."""
    return re2.compile(pattern)


def _pattern(
    validator: Any, pattern: str, instance: Any, schema: dict[str, Any]
) -> Iterator[ValidationError]:
    if validator.is_type(instance, "string") and not _regex(pattern).search(instance):
        # Not the text itself: it can be long, and the message goes back to the model.
        yield ValidationError(f"does not match the pattern {pattern!r}")


# Draft 2020-12 with `pattern` on RE2 instead of Python's backtracking `re`.
_Validator = validators.extend(Draft202012Validator, {"pattern": _pattern})


def _regex_keywords(node: Any) -> tuple[list[str], bool]:
    """Every string `pattern` anywhere in the schema, and whether `patternProperties`
    appears. Walks every object, not only known subschema places: a `$ref` can point
    anywhere in the document."""
    patterns: list[str] = []
    pattern_properties = False
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            for key, value in item.items():
                if key == "pattern" and isinstance(value, str):
                    patterns.append(value)
                elif key == "patternProperties" and isinstance(value, dict):
                    pattern_properties = True
                stack.append(value)
        elif isinstance(item, list):
            stack.extend(item)
    return patterns, pattern_properties


def _unsafe_regex(schema: dict[str, Any]) -> str | None:
    """Why the schema's regular expressions can't be used, or None."""
    patterns, pattern_properties = _regex_keywords(schema)
    if pattern_properties:
        return "patternProperties isn't supported. Name each property under properties instead."
    for pattern in patterns:
        try:
            _regex(pattern)
        except re2.error:
            return (
                f"the pattern {pattern[:80]!r} can't be used. Lookarounds and backreferences"
                " aren't supported."
            )
    return None


def check_schema(schema: Any) -> dict[str, Any]:
    """Validates a JSON Schema someone wants on a version. Raises ValueError if unusable.
    For the API that saves versions (W6), so a broken schema is refused up front."""
    if not isinstance(schema, dict):
        raise ValueError("schema must be a JSON object")
    if len(json.dumps(schema, separators=(",", ":"))) > MAX_SCHEMA_BYTES:
        raise ValueError(f"schema must be at most {MAX_SCHEMA_BYTES} bytes")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ValueError(f"not a valid JSON Schema: {exc.message}") from None
    if problem := _unsafe_regex(schema):
        raise ValueError(problem)
    return schema


def parse_output(version: dict[str, Any], text: str | None) -> OutputResult:
    contract = contract_of(version)
    if contract.preset == "triage":
        try:
            return OutputResult(True, parse_triage(text).model_dump())
        except InvalidOutput as exc:
            return OutputResult(False, error_code="invalid_output", message=str(exc))
    if not text or not text.strip():
        return OutputResult(False, error_code="invalid_output", message="empty answer")
    if contract.preset == "text":
        body = text.strip()
        if len(body) > MAX_TEXT_CHARS:
            return OutputResult(
                False,
                error_code="invalid_output",
                message=f"answer longer than {MAX_TEXT_CHARS} characters",
            )
        return OutputResult(True, body)
    body = text.strip()
    if len(body) > MAX_JSON_CHARS:
        return OutputResult(
            False,
            error_code="invalid_output",
            message=f"answer longer than {MAX_JSON_CHARS} characters",
        )
    body = unfence(body)
    try:
        value = json.loads(body)
    except json.JSONDecodeError as exc:
        return OutputResult(False, error_code="invalid_output", message=f"not JSON ({exc.msg})")
    except RecursionError:
        return OutputResult(False, error_code="invalid_output", message="JSON nested too deeply")
    if contract.schema is not None:
        if problem := _unsafe_regex(contract.schema):
            # Saved before these checks existed: refuse to run it rather than risk it.
            return OutputResult(
                False,
                error_code="output_schema_unsupported",
                message=f"This version's output schema can't be checked: {problem}",
                retryable=False,
            )
        try:
            errors = sorted(
                _Validator(contract.schema).iter_errors(value), key=lambda e: list(e.path)
            )
        except RecursionError:
            return OutputResult(
                False, error_code="invalid_output", message="JSON nested too deeply"
            )
        if errors:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e.path) or 'value'}: {e.message}" for e in errors[:5]
            )
            return OutputResult(False, error_code="invalid_output", message=problems[:500])
    return OutputResult(True, value)


def retry_hint(version: dict[str, Any], problem: str) -> str:
    """What the model is told after an invalid answer, before its one retry."""
    contract = contract_of(version)
    if contract.preset == "triage":
        return (
            f"That answer was not a valid TriageResult ({problem}). Reply with only the"
            f" JSON object, matching this schema: {SCHEMA_HINT}"
        )
    if contract.preset == "text":
        return f"That answer can't be used ({problem}). Reply with your final answer as text."
    schema = (
        f", matching this JSON Schema: {json.dumps(contract.schema, separators=(',', ':'))}"
        if contract.schema
        else ""
    )
    return f"That answer was not valid ({problem}). Reply with only a JSON value{schema}."
