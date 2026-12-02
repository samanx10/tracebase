"""The agent loop: model call, tool calls, repeat, until a valid TriageResult or a limit.

STUB (Day 2): runs in-process after the HTTP response (FastAPI BackgroundTasks).
Not durable: if the API process dies mid-run, the run stays `running`. Day 4
moves execution onto the Postgres job queue with leases, heartbeats and
checkpoints. The loop itself, its limits and its spans stay as they are.
"""

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from app.db import DbPool, one
from app.runtime.approval import decide
from app.runtime.model import (
    ModelError,
    ModelRouter,
    ModelUnavailable,
    ToolCall,
    ToolResultMessage,
    Usage,
    UserMessage,
)
from app.runtime.pricing import cost_usd
from app.runtime.spans import SpanWriter
from app.runtime.triage import SCHEMA_HINT, InvalidOutput, parse_triage
from app.tools import REGISTRY, Tool, ToolArgsError

log = logging.getLogger(__name__)

# One chance to fix a malformed final answer before the run fails.
MAX_OUTPUT_RETRIES = 1


@dataclass
class Outcome:
    status: str  # succeeded | failed
    output: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None


def _failed(code: str, message: str) -> Outcome:
    return Outcome("failed", error_code=code, error_message=message[:500])


@dataclass
class Totals:
    input_tokens: int = 0
    output_tokens: int = 0
    # Stays None once any call's price is unknown: the sum of known + unknown is unknown.
    cost: Decimal | None = Decimal(0)
    steps: int = 0

    def add(self, usage: Usage, cost: Decimal | None) -> None:
        self.input_tokens += usage.input_tokens + usage.cached_input_tokens
        self.output_tokens += usage.output_tokens
        self.cost = None if cost is None or self.cost is None else self.cost + cost


async def execute_run(pool: DbPool, models: ModelRouter, run_id: str) -> None:
    async with pool.connection() as conn:
        # Claim: only a queued run moves to running, so a double trigger runs it once.
        cur = await conn.execute(
            "UPDATE runs SET status = 'running', started_at = now()"
            " WHERE id = %s AND status = 'queued' RETURNING version_id, input",
            (run_id,),
        )
        claimed = await cur.fetchone()
        if claimed is None:
            return
        cur = await conn.execute(
            "SELECT number, system_prompt, model, tools, max_steps FROM agent_versions"
            " WHERE id = %s",
            (claimed["version_id"],),
        )
        version = await one(cur)

    spans = SpanWriter(pool, run_id)
    totals = Totals()
    root = await spans.start(kind="agent", name="agent.run", input=claimed["input"])
    try:
        outcome = await _loop(spans, root, models, version, claimed["input"], totals)
    except Exception as exc:
        log.exception("run %s crashed", run_id)
        outcome = _failed("internal_error", f"{type(exc).__name__}: {exc}")

    await spans.finish(
        root,
        status="ok" if outcome.status == "succeeded" else "error",
        output=outcome.output,
        attrs={
            "model": version["model"],
            "version": version["number"],
            "steps": totals.steps,
            **({"error_code": outcome.error_code} if outcome.error_code else {}),
        },
        input_tokens=totals.input_tokens,
        output_tokens=totals.output_tokens,
        cost_usd=totals.cost,
    )
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE runs SET status = %s, output = %s, error_code = %s, error_message = %s,"
            " input_tokens = %s, output_tokens = %s, cost_usd = %s, finished_at = now()"
            " WHERE id = %s",
            (
                outcome.status,
                Jsonb(outcome.output) if outcome.output is not None else None,
                outcome.error_code,
                outcome.error_message,
                totals.input_tokens,
                totals.output_tokens,
                totals.cost,
                run_id,
            ),
        )


async def _loop(
    spans: SpanWriter,
    root: str,
    models: ModelRouter,
    version: dict[str, Any],
    run_input: dict[str, Any],
    totals: Totals,
) -> Outcome:
    model = version["model"]
    try:
        client = models.client_for(model)
    except ModelUnavailable as exc:
        return _failed("model_unavailable", str(exc))

    tools = {name: REGISTRY[name] for name in version["tools"] if name in REGISTRY}
    specs = [t.spec for t in tools.values()]
    messages: list = [UserMessage(f"Ticket:\n{run_input['ticket']}")]
    retries = 0

    for step in range(1, version["max_steps"] + 1):
        totals.steps = step
        llm = await spans.start(
            kind="llm",
            name="llm.generate",
            parent_id=root,
            input={"step": step, "messages": len(messages)},
        )
        try:
            turn = await client.generate(
                model=model, system=version["system_prompt"], messages=messages, tools=specs
            )
        except ModelError as exc:
            await spans.finish(llm, status="error", attrs={"model": model, "error": str(exc)[:300]})
            return _failed("model_error", str(exc))

        cost = cost_usd(turn.model, turn.usage)
        totals.add(turn.usage, cost)
        await spans.finish(
            llm,
            output={
                "text": turn.text,
                "tool_calls": [{"name": c.name, "args": c.args} for c in turn.tool_calls],
            },
            attrs={
                "model": turn.model,
                "step": step,
                "cached_input_tokens": turn.usage.cached_input_tokens,
                "price_known": cost is not None,
            },
            input_tokens=turn.usage.input_tokens + turn.usage.cached_input_tokens,
            output_tokens=turn.usage.output_tokens,
            cost_usd=cost,
        )
        messages.append(turn.as_message())

        if turn.tool_calls:
            for call in turn.tool_calls:
                messages.append(await _run_tool(spans, root, tools, call))
            continue

        try:
            result = parse_triage(turn.text)
        except InvalidOutput as exc:
            if retries < MAX_OUTPUT_RETRIES:
                retries += 1
                messages.append(
                    UserMessage(
                        f"That answer was not a valid TriageResult ({exc}). Reply with only the"
                        f" JSON object, matching this schema: {SCHEMA_HINT}"
                    )
                )
                continue
            return _failed("invalid_output", str(exc))
        return Outcome("succeeded", output=result.model_dump())

    return _failed("max_steps_exceeded", f"No valid answer within {version['max_steps']} steps")


async def _run_tool(
    spans: SpanWriter, root: str, tools: dict[str, Tool], call: ToolCall
) -> ToolResultMessage:
    span = await spans.start(kind="tool", name=f"tool.{call.name}", parent_id=root, input=call.args)
    tool = tools.get(call.name)
    if tool is None:
        # The model asked for a tool this version doesn't have. Tell it, don't crash.
        result: dict[str, Any] = {"error": "tool_not_available", "tool": call.name}
        await spans.finish(span, status="error", output=result)
        return ToolResultMessage(call, result)
    decision = decide(tool)
    attrs = decision.attrs(tool)
    if not decision.allowed:
        result = {"error": "not_approved", "tool": call.name}
        await spans.finish(span, status="error", output=result, attrs=attrs)
        return ToolResultMessage(call, result)
    try:
        result = tool.run(call.args)
    except ToolArgsError as exc:
        result = {"error": "invalid_args", "details": exc.errors}
        await spans.finish(span, status="error", output=result, attrs=attrs)
        return ToolResultMessage(call, result)
    except Exception as exc:
        log.exception("tool %s failed", call.name)
        result = {"error": "tool_failed", "message": type(exc).__name__}
        await spans.finish(span, status="error", output=result, attrs=attrs)
        return ToolResultMessage(call, result)
    await spans.finish(span, output=result, attrs=attrs)
    return ToolResultMessage(call, result)
