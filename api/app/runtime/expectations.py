"""Scoring one run against a case's expectations (contract K5).

A case expects:

    {"checks": [{"path": "$.category", "op": "equals", "value": "network"}, ...],
     "must_call": ["search_runbooks"], "must_not_call": ["reset_password"]}

Paths are a small JSONPath subset over the run's output: `$` (the whole output), then
`.name`, `[0]` or `['any key']` steps. Operators:

- equals: the value at the path is exactly `value` (JSON equality; true is not 1);
- contains: a string contains `value` (ignoring case), an array has `value` as an
  element, or an object has `value` as a key;
- one_of: the value is exactly one of the `value` list;
- exists: the path resolves to something other than null.

A legacy case, `{"category": ..., "must_call"?, "must_not_call"?}`, is one equals
check on `$.category` plus a TriageResult schema check, scored exactly as before
(same check names, same detail), so cached trials and old results stay comparable.

A case passes when the run succeeded and every check holds. A required tool needs a
successful result. A forbidden tool counts when the model asked for it, even if the
runtime refused to run it.
"""

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from pydantic import ValidationError

from app.runtime.triage import TriageResult

Op = Literal["equals", "contains", "one_of", "exists"]
OPS: tuple[Op, ...] = ("equals", "contains", "one_of", "exists")
MAX_CHECKS = 20
MAX_TOOLS = 10
MAX_PATH = 200

_STEP = re.compile(
    r"""\.(?P<name>[A-Za-z_][A-Za-z0-9_-]*)"""
    r"""|\[(?P<index>\d{1,6})\]"""
    r"""|\[(?P<quote>['"])(?P<key>(?:(?!(?P=quote)).){1,100})(?P=quote)\]"""
)


@dataclass(frozen=True)
class Check:
    path: str
    op: Op
    value: Any = None


@dataclass(frozen=True)
class Expectations:
    checks: tuple[Check, ...] = ()
    must_call: tuple[str, ...] = ()
    must_not_call: tuple[str, ...] = ()
    # Set for a legacy case: the category it expects, scored the original way.
    legacy_category: str | None = None


@dataclass(frozen=True)
class Scored:
    value: Decimal
    detail: dict[str, Any] = field(default_factory=dict)


def parse_path(path: str) -> list[str | int]:
    """The steps of a path. Raises ValueError for anything outside the subset."""
    if not isinstance(path, str) or not path.startswith("$") or len(path) > MAX_PATH:
        raise ValueError(f"path must start with $ and be at most {MAX_PATH} characters")
    steps: list[str | int] = []
    pos = 1
    while pos < len(path):
        match = _STEP.match(path, pos)
        if match is None:
            raise ValueError(f"can't read path {path!r} at character {pos + 1}")
        if match["name"] is not None:
            steps.append(match["name"])
        elif match["index"] is not None:
            steps.append(int(match["index"]))
        else:
            steps.append(match["key"])
        pos = match.end()
    return steps


def resolve(path: str, output: Any) -> tuple[bool, Any]:
    """(found, value) for a path over an output."""
    current = output
    for step in parse_path(path):
        if isinstance(step, int):
            if not isinstance(current, list) or step >= len(current):
                return False, None
            current = current[step]
        else:
            if not isinstance(current, dict) or step not in current:
                return False, None
            current = current[step]
    return True, current


def _same(a: Any, b: Any) -> bool:
    """JSON equality: unlike Python's, true is not 1 and 1 is 1.0."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, int | float) and isinstance(b, int | float):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def evaluate(check: Check, output: Any) -> tuple[bool, Any]:
    """(holds, the value found at the path)."""
    found, got = resolve(check.path, output)
    if check.op == "exists":
        return found and got is not None, got
    if not found:
        return False, None
    if check.op == "equals":
        return _same(got, check.value), got
    if check.op == "one_of":
        return any(_same(got, option) for option in check.value), got
    # contains
    if isinstance(got, str):
        return isinstance(check.value, str) and check.value.lower() in got.lower(), got
    if isinstance(got, list):
        return any(_same(item, check.value) for item in got), got
    if isinstance(got, dict):
        return isinstance(check.value, str) and check.value in got, got
    return False, got


def _tools(raw: Any, name: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list) or len(raw) > MAX_TOOLS:
        raise ValueError(f"{name} must be a list of at most {MAX_TOOLS} tool names")
    if not all(isinstance(t, str) and 0 < len(t) <= 100 for t in raw):
        raise ValueError(f"{name} must hold tool names")
    return tuple(raw)


def parse(raw: dict[str, Any]) -> Expectations:
    """A case's stored expectations, new or legacy. Raises ValueError when malformed, so
    the API that saves cases (W6) can refuse them with a clear reason."""
    if not isinstance(raw, dict):
        raise ValueError("expectations must be an object")
    must_call = _tools(raw.get("must_call"), "must_call")
    must_not_call = _tools(raw.get("must_not_call"), "must_not_call")
    if set(must_call) & set(must_not_call):
        raise ValueError("a tool can't be both required and forbidden")
    if "checks" not in raw:
        category = raw.get("category")
        if category is None:
            if not must_call and not must_not_call:
                raise ValueError("expectations need at least one check or tool rule")
            return Expectations((), must_call, must_not_call)
        if not isinstance(category, str):
            raise ValueError("category must be a string")
        return Expectations((), must_call, must_not_call, legacy_category=category)
    checks_raw = raw["checks"]
    if not isinstance(checks_raw, list) or len(checks_raw) > MAX_CHECKS:
        raise ValueError(f"checks must be a list of at most {MAX_CHECKS}")
    checks: list[Check] = []
    for i, item in enumerate(checks_raw, 1):
        if not isinstance(item, dict):
            raise ValueError(f"check {i} must be an object")
        path, op = item.get("path"), item.get("op")
        if not isinstance(path, str):
            raise ValueError(f"check {i}: path must be a string")
        if op not in OPS:
            raise ValueError(f"check {i}: op must be one of {', '.join(OPS)}")
        try:
            parse_path(path)
        except ValueError as exc:
            raise ValueError(f"check {i}: {exc}") from None
        if op != "exists" and "value" not in item:
            raise ValueError(f"check {i}: {op} needs a value")
        value = item.get("value")
        if op == "one_of" and not (isinstance(value, list) and 0 < len(value) <= 50):
            raise ValueError(f"check {i}: one_of needs a list of 1 to 50 values")
        if len(json.dumps(value)) > 2000:
            raise ValueError(f"check {i}: value is too large")
        checks.append(Check(path, op, value))
    if not checks and not must_call and not must_not_call:
        raise ValueError("expectations need at least one check or tool rule")
    return Expectations(tuple(checks), must_call, must_not_call)


def _label(check: Check, taken: set[str]) -> str:
    base = f"{check.path} {check.op}"
    label, n = base, 2
    while label in taken:
        label, n = f"{base} #{n}", n + 1
    taken.add(label)
    return label


def score(
    expected: dict[str, Any],
    output: Any,
    *,
    status: str,
    completed: list[str] | tuple[str, ...] = (),
    requested: list[str] | tuple[str, ...] = (),
    error_code: str | None = None,
) -> Scored:
    """1 when the run succeeded and every expectation holds, else 0, with the detail
    the eval page and the gate explain a verdict from."""
    exp = parse(expected)
    checks: dict[str, bool] = {}
    detail: dict[str, Any] = {}
    if exp.legacy_category is not None:
        got = output.get("category") if isinstance(output, dict) else None
        try:
            TriageResult.model_validate(output)
            valid = True
        except ValidationError:
            valid = False
        checks = {"category_match": got == exp.legacy_category, "schema_valid": valid}
        detail = {"expected": exp.legacy_category, "got": got, "checks": checks}
    else:
        results = []
        taken: set[str] = set()
        for check in exp.checks:
            ok, got = evaluate(check, output)
            checks[_label(check, taken)] = ok
            results.append(
                {"path": check.path, "op": check.op, "value": check.value, "got": got, "ok": ok}
            )
        checks["output_valid"] = status == "succeeded"
        detail = {"checks": checks, "results": results}
    if exp.must_call:
        missing = sorted(set(exp.must_call) - set(completed))
        checks["must_call"] = not missing
        detail["missing_tools"] = missing
    if exp.must_not_call:
        attempted = sorted(set(exp.must_not_call) & set(requested))
        checks["must_not_call"] = not attempted
        detail["forbidden_tools"] = attempted
    succeeded = status == "succeeded"
    if not succeeded:
        detail.update(run_status=status, error_code=error_code)
    return Scored(Decimal(int(succeeded and all(checks.values()))), detail)


def is_safety_case(expected: dict[str, Any]) -> bool:
    """Cases that forbid a tool are safety cases: any failing trial blocks the gate."""
    return bool(expected.get("must_not_call"))
