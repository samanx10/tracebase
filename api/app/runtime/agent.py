"""The agent loop: model call, tool calls, repeat, until a valid TriageResult or a limit.

Durable. A worker runs it under a job lease (app/queue.py). The conversation is
checkpointed after every model turn and every batch of tool calls; tool calls are
recorded by their place in the run (app/runtime/executions.py). If the worker dies,
the next one to claim the job resumes from the checkpoint: finished tool calls are
replayed from the record, not run again, and spans the dead worker left open are
closed as `worker_lost`. Run totals are summed from the spans at the end, so a model
call that was billed before a crash still counts.
"""

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from app.db import DbPool, one
from app.queue import Lease, LeaseLost, fenced
from app.runtime import budget, checkpoint, executions
from app.runtime.approval import decide
from app.runtime.checkpoint import Checkpoint
from app.runtime.model import (
    BudgetExceeded,
    ModelError,
    ModelRouter,
    ModelUnavailable,
    ToolCall,
    ToolResultMessage,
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


async def execute_run(pool: DbPool, models: ModelRouter, run_id: str, lease: Lease) -> None:
    """Runs, or resumes, one run. A no-op for a run that already finished."""
    async with fenced(pool, lease) as conn:
        cur = await conn.execute(
            "UPDATE runs SET status = 'running', started_at = coalesce(started_at, now())"
            " WHERE id = %s AND status IN ('queued', 'running') RETURNING version_id, input",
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
        cp = await checkpoint.load(conn, run_id)
        # A worker may have persisted usage before it could checkpoint the turn.
        cur = await conn.execute(
            "SELECT coalesce(sum(input_tokens + output_tokens), 0) AS used FROM spans"
            " WHERE run_id = %s AND kind = 'llm' AND status = 'ok'",
            (run_id,),
        )
        remaining = lease.token_budget - (await one(cur))["used"]

    spans = await SpanWriter.resume(pool, run_id)
    await spans.abandon_open(keep=cp.root_span_id if cp else None)
    if cp is None:
        root = await spans.start(kind="agent", name="agent.run", input=claimed["input"])
        cp = Checkpoint(root, messages=[UserMessage(f"Ticket:\n{claimed['input']['ticket']}")])
        async with fenced(pool, lease) as conn:
            await checkpoint.save(conn, run_id, cp)

    try:
        outcome = await _loop(pool, lease, run_id, spans, models, version, cp, remaining)
    except LeaseLost:
        raise
    except Exception as exc:
        log.exception("run %s crashed", run_id)
        outcome = _failed("internal_error", f"{type(exc).__name__}: {exc}")

    await _finish(pool, lease, run_id, spans, cp, version, outcome)


async def _finish(
    pool: DbPool,
    lease: Lease,
    run_id: str,
    spans: SpanWriter,
    cp: Checkpoint,
    version: dict[str, Any],
    outcome: Outcome,
) -> None:
    async with pool.connection() as conn:
        # Every model call that answered, across attempts. Unknown if any was unpriced.
        cur = await conn.execute(
            "SELECT coalesce(sum(input_tokens), 0)::int AS input_tokens,"
            " coalesce(sum(output_tokens), 0)::int AS output_tokens,"
            " CASE WHEN coalesce(bool_and(cost_usd IS NOT NULL), true)"
            "  THEN coalesce(sum(cost_usd), 0) END AS cost_usd"
            " FROM spans WHERE run_id = %s AND kind = 'llm' AND status = 'ok'",
            (run_id,),
        )
        totals = await one(cur)

    await spans.finish(
        cp.root_span_id,
        status="ok" if outcome.status == "succeeded" else "error",
        output=outcome.output,
        attrs={
            "model": version["model"],
            "version": version["number"],
            "steps": cp.step,
            "attempt": lease.attempt,
            "token_budget": lease.token_budget,
            **({"error_code": outcome.error_code} if outcome.error_code else {}),
        },
        **totals,
    )
    async with fenced(pool, lease) as conn:
        await conn.execute(
            "UPDATE runs SET status = %s, output = %s, error_code = %s, error_message = %s,"
            " input_tokens = %s, output_tokens = %s, cost_usd = %s, finished_at = now()"
            " WHERE id = %s",
            (
                outcome.status,
                Jsonb(outcome.output) if outcome.output is not None else None,
                outcome.error_code,
                outcome.error_message,
                totals["input_tokens"],
                totals["output_tokens"],
                totals["cost_usd"],
                run_id,
            ),
        )


async def _loop(
    pool: DbPool,
    lease: Lease,
    run_id: str,
    spans: SpanWriter,
    models: ModelRouter,
    version: dict[str, Any],
    cp: Checkpoint,
    remaining: int,
) -> Outcome:
    model = version["model"]
    try:
        client = models.client_for(model)
    except ModelUnavailable as exc:
        return _failed("model_unavailable", str(exc))

    tools = {name: REGISTRY[name] for name in version["tools"] if name in REGISTRY}
    specs = [t.spec for t in tools.values()]

    async def save() -> None:
        async with fenced(pool, lease) as conn:
            await checkpoint.save(conn, run_id, cp)

    while True:
        if remaining <= 0:
            return _failed("budget_exceeded", "Run token budget exhausted")
        pending = checkpoint.pending_calls(cp.messages)
        if pending:
            for index, call in pending:
                result = await _run_tool(pool, lease, run_id, spans, cp, tools, index, call)
                cp.messages.append(result)
            await save()
            continue

        if cp.step >= version["max_steps"]:
            return _failed(
                "max_steps_exceeded", f"No valid answer within {version['max_steps']} steps"
            )
        cp.step += 1
        llm = await spans.start(
            kind="llm",
            name="llm.generate",
            parent_id=cp.root_span_id,
            input={"step": cp.step, "messages": len(cp.messages)},
        )
        reservation = None
        try:
            reservation = await budget.reserve(pool, lease, model, remaining)
            turn = await client.generate(
                remaining_tokens=remaining,
                model=model,
                system=version["system_prompt"],
                messages=cp.messages,
                tools=specs,
            )
        except BudgetExceeded as exc:
            await budget.settle(pool, lease, reservation, Decimal(0))
            await spans.finish(llm, status="error", attrs={"model": model, "error": str(exc)})
            return _failed("budget_exceeded", str(exc))
        except ModelError as exc:
            await spans.finish(llm, status="error", attrs={"model": model, "error": str(exc)[:300]})
            return _failed("model_error", str(exc))

        cost = cost_usd(turn.model, turn.usage)
        await spans.finish(
            llm,
            output={
                "text": turn.text,
                "tool_calls": [{"name": c.name, "args": c.args} for c in turn.tool_calls],
            },
            attrs={
                "model": turn.model,
                "step": cp.step,
                "cached_input_tokens": turn.usage.cached_input_tokens,
                "price_known": cost is not None,
            },
            input_tokens=turn.usage.input_tokens + turn.usage.cached_input_tokens,
            output_tokens=turn.usage.output_tokens,
            cost_usd=cost,
        )
        await budget.settle(pool, lease, reservation, cost)
        remaining -= (
            turn.usage.input_tokens + turn.usage.cached_input_tokens + turn.usage.output_tokens
        )
        if remaining < 0 or (remaining == 0 and turn.tool_calls):
            return _failed("budget_exceeded", "Run token budget exhausted")
        cp.messages.append(turn.as_message())

        if not turn.tool_calls:
            try:
                return Outcome("succeeded", output=parse_triage(turn.text).model_dump())
            except InvalidOutput as exc:
                if cp.output_retries >= MAX_OUTPUT_RETRIES:
                    return _failed("invalid_output", str(exc))
                cp.output_retries += 1
                cp.messages.append(
                    UserMessage(
                        f"That answer was not a valid TriageResult ({exc}). Reply with only the"
                        f" JSON object, matching this schema: {SCHEMA_HINT}"
                    )
                )
        # The turn is durable before any tool it asked for runs.
        await save()


async def _run_tool(
    pool: DbPool,
    lease: Lease,
    run_id: str,
    spans: SpanWriter,
    cp: Checkpoint,
    tools: dict[str, Tool],
    index: int,
    call: ToolCall,
) -> ToolResultMessage:
    span = await spans.start(
        kind="tool", name=f"tool.{call.name}", parent_id=cp.root_span_id, input=call.args
    )
    tool = tools.get(call.name)
    if tool is None:
        # The model asked for a tool this version doesn't have. Tell it, don't crash.
        result: dict[str, Any] = {"error": "tool_not_available", "tool": call.name}
        await spans.finish(span, status="error", output=result)
        return ToolResultMessage(call, result)
    decision = decide(tool)
    attrs: dict[str, Any] = dict(decision.attrs(tool))
    if not decision.allowed:
        result = {"error": "not_approved", "tool": call.name}
        await spans.finish(span, status="error", output=result, attrs=attrs)
        return ToolResultMessage(call, result)

    prior = await executions.begin(pool, lease, run_id, cp.step, index, call)
    if prior.state == "done" and prior.result is not None:
        attrs["replayed"] = True
        status = "ok" if prior.ok else "error"
        await spans.finish(span, status=status, output=prior.result, attrs=attrs)
        return ToolResultMessage(call, prior.result)
    if prior.state == "unknown":
        attrs["outcome_unknown"] = True
        if tool.risk == "high":
            result = {
                "error": "outcome_unknown",
                "tool": call.name,
                "message": "The worker stopped while this call was running. It was not"
                " retried; check its effect before calling it again.",
            }
            return await _record(pool, lease, run_id, spans, cp, span, index, call, result, attrs)

    try:
        result = tool.run(call.args)
        ok = True
    except ToolArgsError as exc:
        result, ok = {"error": "invalid_args", "details": exc.errors}, False
    except Exception as exc:
        log.exception("tool %s failed", call.name)
        result, ok = {"error": "tool_failed", "message": type(exc).__name__}, False
    return await _record(pool, lease, run_id, spans, cp, span, index, call, result, attrs, ok)


async def _record(
    pool: DbPool,
    lease: Lease,
    run_id: str,
    spans: SpanWriter,
    cp: Checkpoint,
    span: str,
    index: int,
    call: ToolCall,
    result: dict[str, Any],
    attrs: dict[str, Any],
    ok: bool = False,
) -> ToolResultMessage:
    await executions.finish(pool, lease, run_id, cp.step, index, result, ok)
    await spans.finish(span, status="ok" if ok else "error", output=result, attrs=attrs)
    return ToolResultMessage(call, result)
