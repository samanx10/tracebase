"""Cases at scale (plan W6 item 6): what a case expects, bulk import, export and edits.

A case's `expected` column holds either the legacy triage form
(`{"category", "must_call"?, "must_not_call"?}`) or JSON-path expectations
(`{"checks": [...], "must_call"?, "must_not_call"?}`, contract K5). Both are checked by
`runtime.expectations.parse`, the same parser the eval scorer uses, so a case that is
saved can always be scored.

Editing a case changes what `suite_matches()` compares, so every passing gate that
included the case goes stale and needs a new eval before it can promote.

Import formats (at most MAX_ROWS rows, MAX_IMPORT_BYTES of text):

- `jsonl`: one object per line, the shape `export.jsonl` writes:
  `{"name"?, "input": text | object, "expectations"? | "expected_category"?,
  "must_call"?, "must_not_call"?}`. `ticket` is accepted for `input`.
- `csv`: a header row, then one case per row. Columns: `input` (required), `name`,
  `expected_category`, `must_call` and `must_not_call` (tool names separated by `;`),
  `expectations` (a JSON object), and any column named like a path (`$.total`), which
  becomes an equals check on that path (the cell is read as JSON when it parses).
- `lines`: one input per line, all with the same expectations (the Add-cases sheet).
"""

import csv
import io
import json
from collections.abc import Iterator
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, status
from fastapi.responses import Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from app.agents import (
    AgentId,
    archived_error,
    check_input,
    input_text,
    input_value,
    stored_input,
)
from app.db import DbConn, new_id
from app.deps import CurrentScope, Pool, Scope
from app.errors import ApiError
from app.runtime import expectations as expect

router = APIRouter(tags=["cases"])

CaseId = Annotated[str, Path(pattern=r"^case_[0-9a-f]{12}$")]
Category = Literal["access", "network", "hardware", "software", "security", "other"]
CATEGORIES: tuple[str, ...] = ("access", "network", "hardware", "software", "security", "other")
ToolName = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{1,100}$")]

MAX_ROWS = 500
MAX_IMPORT_BYTES = 2_000_000
# What a case with no stated expectation checks: the run produced a valid output.
OUTPUT_EXISTS: dict[str, Any] = {"checks": [{"path": "$", "op": "exists"}]}


class Expectation(BaseModel):
    """What a correct answer looks like, in either form. Exactly one way to say it:
    the triage shorthand (`expected_category`), or `expectations` (K5)."""

    expected_category: Category | None = None
    expectations: dict[str, Any] | None = None
    must_call: list[ToolName] = Field(default_factory=list, max_length=10)
    must_not_call: list[ToolName] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def consistent(self):
        if self.expected_category is not None and self.expectations is not None:
            raise ValueError("send expected_category or expectations, not both")
        if set(self.must_call) & set(self.must_not_call):
            raise ValueError("A tool cannot be both required and forbidden")
        return self

    def stored(self, *, default: dict[str, Any] | None = None) -> dict[str, Any]:
        """The `expected` value to store. Raises ValueError with the reason when it
        can't be scored. `default` stands in when nothing at all is stated."""
        return normalize(
            category=self.expected_category,
            expectations=self.expectations,
            must_call=self.must_call,
            must_not_call=self.must_not_call,
            default=default,
        )


def normalize(
    *,
    category: str | None = None,
    expectations: dict[str, Any] | None = None,
    must_call: list[str] | tuple[str, ...] = (),
    must_not_call: list[str] | tuple[str, ...] = (),
    default: dict[str, Any] | None = None,
) -> dict[str, Any]:
    raw: dict[str, Any]
    if expectations is not None:
        raw = dict(expectations)
        # Tool rules given beside the object join the object's own.
        if must_call:
            raw["must_call"] = [*raw.get("must_call", []), *must_call]
        if must_not_call:
            raw["must_not_call"] = [*raw.get("must_not_call", []), *must_not_call]
        if "category" in raw and "checks" in raw:
            raise ValueError("use checks or category, not both")
    elif category is not None:
        if category not in CATEGORIES:
            raise ValueError(f"category must be one of {', '.join(CATEGORIES)}")
        raw = {"category": category}
        if must_call:
            raw["must_call"] = list(must_call)
        if must_not_call:
            raw["must_not_call"] = list(must_not_call)
    elif must_call or must_not_call:
        raw = {"checks": []}
        if must_call:
            raw["must_call"] = list(must_call)
        if must_not_call:
            raw["must_not_call"] = list(must_not_call)
    elif default is not None:
        raw = dict(default)
    else:
        raise ValueError("say what a correct answer looks like (a category or a check)")
    parsed = expect.parse(raw)
    out: dict[str, Any] = {}
    if parsed.legacy_category is not None:
        out["category"] = parsed.legacy_category
    else:
        out["checks"] = [
            {"path": c.path, "op": c.op} | ({} if c.op == "exists" else {"value": c.value})
            for c in parsed.checks
        ]
    if parsed.must_call:
        out["must_call"] = sorted(set(parsed.must_call))
    if parsed.must_not_call:
        out["must_not_call"] = sorted(set(parsed.must_not_call))
    return out


def case_name(stored: dict[str, Any]) -> str:
    text = " ".join(input_text(stored).split())
    return text if len(text) <= 60 else text[:59].rstrip() + "…"


async def lock_agent(conn: DbConn, scope: Scope, agent_id: str) -> dict[str, Any]:
    """Row-locks the agent and reads its live contract. 404 if it isn't the caller's."""
    cur = await conn.execute(
        "SELECT a.id, a.live_version_id, a.archived_at, v.output_schema"
        " FROM agents a LEFT JOIN agent_versions v ON v.id = a.live_version_id"
        " WHERE a.project_id = %s AND a.id = %s FOR UPDATE OF a",
        (scope.project, agent_id),
    )
    agent = await cur.fetchone()
    if agent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
    return agent


CASE_COLUMNS = (
    "id, name, input, expected, source_run_id, source, created_at, updated_at, recorded_tools"
)


def present(case: dict[str, Any]) -> dict[str, Any]:
    """A case as the API shows it. `recorded_tools` is large; only whether it has any."""
    recorded = case.pop("recorded_tools", None)
    case["has_recordings"] = bool(recorded)
    return case


# ---------------------------------------------------------------- edit


class CaseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    expected_category: Category | None = None
    expectations: dict[str, Any] | None = None
    must_call: list[ToolName] | None = Field(default=None, max_length=10)
    must_not_call: list[ToolName] | None = Field(default=None, max_length=10)


@router.patch("/agents/{agent_id}/cases/{case_id}")
async def update_case(
    agent_id: AgentId, case_id: CaseId, body: CaseUpdate, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    """Rename a case or change what it expects. Changing expectations stales every gate
    that included the case: those evals can't promote until a new one runs."""
    sent = body.model_fields_set
    async with pool.connection() as conn, conn.transaction():
        agent = await lock_agent(conn, scope, agent_id)
        if agent["archived_at"] is not None:
            raise archived_error()
        cur = await conn.execute(
            f"SELECT {CASE_COLUMNS} FROM eval_cases WHERE id = %s AND agent_id = %s"  # type: ignore[arg-type]
            " AND project_id = %s",
            (case_id, agent_id, scope.project),
        )
        case = await cur.fetchone()
        if case is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Case not found")
        expected = case["expected"]
        if sent & {"expected_category", "expectations", "must_call", "must_not_call"}:
            if body.expected_category is not None and body.expectations is not None:
                raise ApiError(
                    422, "invalid_expectations", "Send expected_category or expectations."
                )
            category, exp_obj = body.expected_category, body.expectations
            if category is None and exp_obj is None:
                # Only tool rules sent: keep what the case checks.
                if "checks" in expected:
                    exp_obj = {"checks": expected["checks"]}
                else:
                    category = expected.get("category")

            def rules(sent_list: list[str] | None, key: str) -> list[str]:
                # A new expectations object is complete; otherwise unsent rules stay.
                if sent_list is not None:
                    return sent_list
                return [] if body.expectations is not None else list(expected.get(key, []))

            try:
                expected = normalize(
                    category=category,
                    expectations=exp_obj,
                    must_call=rules(body.must_call, "must_call"),
                    must_not_call=rules(body.must_not_call, "must_not_call"),
                )
            except ValueError as exc:
                raise ApiError(422, "invalid_expectations", str(exc)) from None
        name = body.name if "name" in sent and body.name else case["name"]
        cur = await conn.execute(
            "UPDATE eval_cases SET name = %s, expected = %s, updated_at = clock_timestamp(),"
            " updated_by = %s WHERE id = %s"
            f" RETURNING {CASE_COLUMNS}",  # type: ignore[arg-type]
            (name, Jsonb(expected), scope.user, case_id),
        )
        updated = await cur.fetchone()
        assert updated is not None
        cur = await conn.execute(
            "SELECT count(*) AS n FROM eval_runs e WHERE e.agent_id = %s AND e.verdict = 'pass'"
            " AND EXISTS (SELECT FROM eval_suite s WHERE s.eval_id = e.id AND s.case_id = %s)"
            " AND NOT EXISTS (SELECT FROM promotions p WHERE p.eval_id = e.id)",
            (agent_id, case_id),
        )
        stale = (await cur.fetchone() or {"n": 0})["n"]
        changed = updated["expected"] != case["expected"] or updated["name"] != case["name"]
        return {**present(updated), "staled_evals": stale if changed else 0}


# ---------------------------------------------------------------- import


class ImportBody(BaseModel):
    format: Literal["jsonl", "csv", "lines"]
    content: str = Field(min_length=1, max_length=MAX_IMPORT_BYTES)
    # Check every row and report, without saving anything.
    dry_run: bool = False
    # For `lines` (and rows that state nothing): what each case expects.
    expected_category: Category | None = None
    expectations: dict[str, Any] | None = None
    must_call: list[ToolName] = Field(default_factory=list, max_length=10)
    must_not_call: list[ToolName] = Field(default_factory=list, max_length=10)


class RowError(ValueError):
    pass


def _tool_list(cell: Any, column: str) -> list[str]:
    if cell is None or cell == "":
        return []
    if isinstance(cell, list):
        items = cell
    elif isinstance(cell, str):
        items = [t.strip() for t in cell.replace(",", ";").split(";")]
    else:
        raise RowError(f"{column} must be a list of tool names")
    names = [str(t) for t in items if str(t)]
    for name in names:
        if not (0 < len(name) <= 100) or not all(ch.isalnum() or ch in "_.-" for ch in name):
            raise RowError(f"{column}: {name!r} isn't a tool name")
    return names


# What json.loads raises for text it can't turn into a value: bad JSON, and nesting
# deeper than the interpreter's recursion limit.
UNREADABLE_JSON = (json.JSONDecodeError, RecursionError)


def _cell_value(text: str) -> Any:
    try:
        return json.loads(text)
    except UNREADABLE_JSON:
        return text


# Deepest nesting a row may have. Deeper rows are refused before anything else reads
# them recursively (encoding, hashing, storing).
MAX_DEPTH = 64


def _too_deep(value: Any) -> bool:
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if depth > MAX_DEPTH:
            return True
        if isinstance(item, dict):
            stack.extend((v, depth + 1) for v in item.values())
        elif isinstance(item, list):
            stack.extend((v, depth + 1) for v in item)
    return False


def _json_error(exc: Exception) -> RowError:
    if isinstance(exc, json.JSONDecodeError):
        return RowError(f"not JSON ({exc.msg})")
    return RowError("not JSON (nested too deeply)")


def _lines(content: str) -> Iterator[tuple[int, str]]:
    """Numbered lines, read one at a time (\n, \r\n or \r)."""
    return enumerate(io.StringIO(content, newline=None), 1)


def _rows(body: ImportBody, limit: int) -> list[tuple[int, dict[str, Any] | RowError]]:
    """(line or row number, the row as a JSONL-shaped dict, or why it can't be read).
    Stops after `limit` non-empty rows: the caller refuses a longer import, so the rest
    is never parsed."""
    out: list[tuple[int, dict[str, Any] | RowError]] = []
    if body.format == "lines":
        for n, line in _lines(body.content):
            if line.strip():
                out.append((n, {"input": line.strip()}))
                if len(out) >= limit:
                    break
        return out
    if body.format == "jsonl":
        for n, line in _lines(body.content):
            if not line.strip():
                continue
            if len(out) >= limit:
                break
            try:
                row = json.loads(line)
            except UNREADABLE_JSON as exc:
                out.append((n, _json_error(exc)))
                continue
            if not isinstance(row, dict):
                out.append((n, RowError("not a JSON object")))
            elif _too_deep(row):
                out.append((n, RowError(f"nested more than {MAX_DEPTH} levels deep")))
            else:
                out.append((n, row))
        return out
    reader = csv.reader(io.StringIO(body.content.lstrip("\ufeff")))
    try:
        header = [h.strip() for h in next(reader)]
    except StopIteration:
        return out
    except csv.Error as exc:
        return [(1, RowError(f"can't read the header row ({exc})"))]
    if "input" not in header and "ticket" not in header:
        return [(1, RowError("the header row needs an input column"))]
    known = {"name", "input", "ticket", "expected_category", "category", "must_call"}
    known |= {"must_not_call", "expectations"}
    unknown = [h for h in header if h and h not in known and not h.startswith("$")]
    if unknown:
        return [(1, RowError(f"unknown columns: {', '.join(unknown)}"))]
    try:
        for n, cells in enumerate(reader, 2):
            if not any(c.strip() for c in cells):
                continue
            if len(out) >= limit:
                break
            if len(cells) > len(header):
                out.append((n, RowError(f"{len(cells)} cells for {len(header)} columns")))
                continue
            record = dict(zip(header, cells, strict=False))
            row: dict[str, Any] = {}
            checks: list[dict[str, Any]] = []
            for key, cell in record.items():
                if key.startswith("$"):
                    if cell != "":
                        checks.append({"path": key, "op": "equals", "value": _cell_value(cell)})
                elif cell != "":
                    row[key] = cell
            if "expectations" in row:
                try:
                    row["expectations"] = json.loads(row["expectations"])
                except UNREADABLE_JSON:
                    out.append((n, RowError("expectations must be a JSON object")))
                    continue
            if _too_deep(row) or any(_too_deep(c["value"]) for c in checks):
                out.append((n, RowError(f"nested more than {MAX_DEPTH} levels deep")))
                continue
            if checks:
                existing = row.get("expectations")
                if existing is not None and not isinstance(existing, dict):
                    out.append((n, RowError("expectations must be a JSON object")))
                    continue
                merged = dict(existing or {})
                merged["checks"] = [*merged.get("checks", []), *checks]
                row["expectations"] = merged
            out.append((n, row))
    except csv.Error as exc:
        out.append((reader.line_num, RowError(f"can't read this row ({exc})")))
    return out


def _parse_row(
    row: dict[str, Any], contract: dict[str, Any] | None, default: dict[str, Any] | None
) -> tuple[str | None, dict[str, Any], dict[str, Any]]:
    """(name, stored input, stored expected). Raises RowError."""
    allowed = {"name", "input", "ticket", "expected_category", "category", "must_call"}
    allowed |= {"must_not_call", "expectations", "expected"}
    extra = sorted(set(row) - allowed)
    if extra:
        raise RowError(f"unknown fields: {', '.join(extra)}")
    ticket = "ticket" in row and "input" not in row
    value = row.get("input", row.get("ticket"))
    if isinstance(value, str):
        value = value.strip()
    if value is None or value == "" or value == {}:
        raise RowError("input is empty")
    if not isinstance(value, str | dict):
        raise RowError("input must be text or a JSON object")
    try:
        check_input(value)
    except ValueError as exc:
        raise RowError(str(exc)) from None
    name = row.get("name")
    if name is not None:
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 120:
            raise RowError("name must be 1 to 120 characters")
        name = name.strip()
    exp = row.get("expectations", row.get("expected"))
    if exp is not None and not isinstance(exp, dict):
        raise RowError("expectations must be a JSON object")
    category = row.get("expected_category", row.get("category"))
    if category is not None and not isinstance(category, str):
        raise RowError("expected_category must be text")
    try:
        expected = normalize(
            category=category or None,
            expectations=exp,
            must_call=_tool_list(row.get("must_call"), "must_call"),
            must_not_call=_tool_list(row.get("must_not_call"), "must_not_call"),
            default=default,
        )
    except ValueError as exc:
        raise RowError(str(exc)) from None
    return name, stored_input(value, contract, ticket=ticket), expected


@router.post("/agents/{agent_id}/cases/import")
async def import_cases(
    agent_id: AgentId, body: ImportBody, scope: CurrentScope, pool: Pool
) -> dict[str, Any]:
    """Adds many cases at once. Every row is checked; valid rows are saved (all in one
    transaction) and the report says what happened to each row. With `dry_run`,
    nothing is saved. A row with the same input as an existing case, or as an earlier
    row, is refused."""
    try:
        shared = Expectation(
            expected_category=body.expected_category,
            expectations=body.expectations,
            must_call=body.must_call,
            must_not_call=body.must_not_call,
        )
        stated = (
            body.expected_category is not None
            or body.expectations is not None
            or body.must_call
            or body.must_not_call
        )
        default = shared.stored() if stated else None
    except ValueError as exc:
        raise ApiError(422, "invalid_expectations", str(exc)) from None
    rows = _rows(body, MAX_ROWS + 1)
    if len(rows) > MAX_ROWS:
        raise ApiError(
            413, "too_many_rows", f"More than {MAX_ROWS} rows. Import at most {MAX_ROWS} at a time."
        )
    async with pool.connection() as conn, conn.transaction():
        agent = await lock_agent(conn, scope, agent_id)
        if agent["archived_at"] is not None:
            raise archived_error()
        contract = agent["output_schema"]
        if default is None and contract is not None:
            default = OUTPUT_EXISTS
        cur = await conn.execute(
            "SELECT id, input FROM eval_cases WHERE agent_id = %s", (agent_id,)
        )
        seen: dict[str, str] = {
            json.dumps(r["input"], sort_keys=True): r["id"] for r in await cur.fetchall()
        }
        report: list[dict[str, Any]] = []
        valid: list[tuple[int, str, dict[str, Any], dict[str, Any]]] = []
        for n, row in rows:
            if isinstance(row, RowError):
                report.append({"row": n, "ok": False, "error": str(row)})
                continue
            try:
                name, stored, expected = _parse_row(row, contract, default)
            except RowError as exc:
                report.append({"row": n, "ok": False, "error": str(exc)})
                continue
            key = json.dumps(stored, sort_keys=True)
            if key in seen:
                where = seen[key]
                report.append(
                    {
                        "row": n,
                        "ok": False,
                        "error": f"same input as {'row ' + where if where.isdigit() else where}",
                    }
                )
                continue
            seen[key] = str(n)
            valid.append((n, name or case_name(stored), stored, expected))
            report.append({"row": n, "ok": True, "name": name or case_name(stored)})
        created: dict[int, str] = {}
        if not body.dry_run:
            for n, name, stored, expected in valid:
                case_id = new_id("case")
                await conn.execute(
                    "INSERT INTO eval_cases (id, project_id, agent_id, name, input, expected,"
                    " created_by, source) VALUES (%s, %s, %s, %s, %s, %s, %s, 'import')",
                    (
                        case_id,
                        scope.project,
                        agent_id,
                        name,
                        Jsonb(stored),
                        Jsonb(expected),
                        scope.user,
                    ),
                )
                created[n] = case_id
            for item in report:
                if item["ok"]:
                    item["case_id"] = created[item["row"]]
    return {
        "dry_run": body.dry_run,
        "rows": len(rows),
        "valid": len(valid),
        "invalid": len(rows) - len(valid),
        "created": len(created),
        "report": report,
    }


# ---------------------------------------------------------------- export


def export_line(case: dict[str, Any]) -> str:
    """One case in the jsonl import format, so export then import round-trips."""
    stored = case["input"]
    row: dict[str, Any] = {"name": case["name"]}
    if set(stored) == {"ticket"}:
        row["ticket"] = stored["ticket"]
    else:
        row["input"] = input_value(stored)
    row["expectations"] = case["expected"]
    return json.dumps(row, ensure_ascii=False, sort_keys=True)


@router.get("/agents/{agent_id}/cases/export.jsonl")
async def export_cases(agent_id: AgentId, scope: CurrentScope, pool: Pool) -> Response:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT a.slug FROM agents a WHERE a.project_id = %s AND a.id = %s",
            (scope.project, agent_id),
        )
        agent = await cur.fetchone()
        if agent is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
        cur = await conn.execute(
            "SELECT name, input, expected FROM eval_cases WHERE agent_id = %s"
            " ORDER BY created_at, id",
            (agent_id,),
        )
        lines = [export_line(c) for c in await cur.fetchall()]
    body = "".join(line + "\n" for line in lines)
    return Response(
        body,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="{agent["slug"]}-cases.jsonl"'},
    )
