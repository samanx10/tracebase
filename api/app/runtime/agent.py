"""The agent loop: model call, tool calls, repeat, until a valid TriageResult or a limit.

Durable. A worker runs it under a job lease (app/queue.py). The conversation is
checkpointed after every model turn and every batch of tool calls; tool calls are
recorded by their place in the run (app/runtime/executions.py). If the worker dies,
the next one to claim the job resumes from the checkpoint: finished tool calls are
replayed from the record, not run again, and spans the dead worker left open are
closed as `worker_lost`. Run totals are summed from the spans at the end, so a model
call that was billed before a crash still counts.
"""

import asyncio
import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from psycopg import InterfaceError, OperationalError
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout
from pydantic import ValidationError

from app.config import get_settings
from app.db import DbPool, one
from app.queue import Lease, LeaseLost, fenced
from app.runtime import budget, checkpoint, executions
from app.runtime.approval import ApprovalPending, review
from app.runtime.checkpoint import Checkpoint
from app.runtime.model import (
    BudgetExceeded,
    ModelError,
    ModelRouter,
    ModelUnavailable,
    SpendLimitExceeded,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)
from app.runtime.pricing import cost_usd
from app.runtime.providers import ModelRef, model_ref
from app.runtime.spans import Span, SpanWriter
from app.runtime.termination import run_totals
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
            " WHERE id = %s AND status IN ('queued', 'running')"
            " RETURNING version_id, input, eval_case_id, eval_id, project_id, created_by",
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
        recorded = None
        if claimed["eval_case_id"]:
            cur = await conn.execute(
                "SELECT recorded_tools FROM eval_suite WHERE eval_id = %s AND case_id = %s",
                (claimed["eval_id"], claimed["eval_case_id"]),
            )
            recorded = (await one(cur))["recorded_tools"]
        cp = await checkpoint.load(conn, run_id)
        # A worker may have persisted usage before it could checkpoint the turn.
        cur = await conn.execute(
            "SELECT coalesce(sum(CASE WHEN status='ok' THEN input_tokens + output_tokens"
            " ELSE coalesce((attrs->>'reserved_tokens')::int,0) END),0) AS used,"
            " coalesce(sum((attrs->>'reserved_tokens')::int) FILTER (WHERE status<>'ok'),0)"
            " AS uncertain FROM spans"
            " WHERE run_id = %s AND kind = 'llm'",
            (run_id,),
        )
        usage = await one(cur)
        remaining = lease.token_budget - usage["used"]
        uncertain = bool(usage["uncertain"])

    spans = await SpanWriter.resume(pool, run_id, lease, cp.root_span_id if cp else None)
    await spans.abandon_open(keep=spans.root_id)
    if cp is None:
        root = await spans.start(kind="agent", name="agent.run", input=claimed["input"])
        spans.root_id = root
        cp = Checkpoint(root, messages=[UserMessage(f"Ticket:\n{claimed['input']['ticket']}")])
        async with fenced(pool, lease) as conn:
            await checkpoint.save(conn, run_id, cp)

    # Which provider ran and where its key came from; filled on each model turn.
    used: dict[str, str | None] = {"provider": None, "key_scope": None}
    try:
        ref = model_ref(version["model"])
    except ValueError as exc:
        ref, invalid = None, _failed("model_unavailable", str(exc))
    else:
        used["provider"], invalid = ref.provider, None
    try:
        if ref is None:
            assert invalid is not None
            outcome = invalid
        else:
            outcome = await _loop(
                pool,
                lease,
                run_id,
                spans,
                models,
                version,
                cp,
                remaining,
                recorded,
                uncertain,
                ref=ref,
                owner=(claimed["project_id"], claimed["created_by"]),
                used=used,
            )
    except (LeaseLost, ApprovalPending, OperationalError, InterfaceError, PoolTimeout):
        raise
    except Exception as exc:
        log.exception("run %s crashed", run_id)
        outcome = _failed("internal_error", f"{type(exc).__name__}: {exc}")

    await _finish(pool, lease, run_id, spans, cp, version, outcome, used)


async def _finish(
    pool: DbPool,
    lease: Lease,
    run_id: str,
    spans: SpanWriter,
    cp: Checkpoint,
    version: dict[str, Any],
    outcome: Outcome,
    used: dict[str, str | None],
) -> None:
    async with pool.connection() as conn:
        totals = await run_totals(conn, run_id)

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
            **{k: v for k, v in used.items() if v},
            **({"error_code": outcome.error_code} if outcome.error_code else {}),
        },
        **totals,
    )
    async with fenced(pool, lease) as conn:
        await conn.execute(
            "UPDATE runs SET status = %s, output = %s, error_code = %s, error_message = %s,"
            " input_tokens = %s, output_tokens = %s, cost_usd = %s, finished_at = now(),"
            " provider = %s, key_scope = coalesce(%s, key_scope)"
            " WHERE id = %s",
            (
                outcome.status,
                Jsonb(outcome.output) if outcome.output is not None else None,
                outcome.error_code,
                outcome.error_message,
                totals["input_tokens"],
                totals["output_tokens"],
                totals["cost_usd"],
                used["provider"],
                used["key_scope"],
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
    recorded: dict[str, dict[str, Any]] | None,
    uncertain: bool = False,
    *,
    ref: ModelRef,
    owner: tuple[str, str],
    used: dict[str, str | None],
) -> Outcome:
    project, creator = owner

    tools = {name: REGISTRY[name] for name in version["tools"] if name in REGISTRY}
    specs = [t.spec for t in tools.values()]

    async def save() -> None:
        async with fenced(pool, lease) as conn:
            await checkpoint.save(conn, run_id, cp)

    while True:
        if remaining <= 0:
            if uncertain:
                return _failed(
                    "usage_unknown",
                    "An interrupted paid call has unconfirmed usage and no remaining allowance",
                )
            return _failed("budget_exceeded", "Run token budget exhausted")
        pending = checkpoint.pending_calls(cp.messages)
        if pending:
            if cp.step >= version["max_steps"]:
                return _failed("max_steps_exceeded", "No step remains to interpret tool results")
            for index, call in pending:
                tool = tools.get(call.name)
                decision = {"approval": "auto"}
                if tool and tool.risk == "high" and recorded is None:
                    if lease.eval_id:
                        # Seed cases can have no recordings. Never execute a write in an eval.
                        recorded = {}
                    else:
                        try:
                            tool.args_model.model_validate(call.args)
                        except ValidationError:
                            decision = {"approval": "invalid_args"}
                        else:
                            decision = await review(pool, lease, cp, index, call)
                async with spans.span(
                    kind="tool", name=f"tool.{call.name}", input=call.args
                ) as span:
                    if recorded is None:
                        span.attrs.update(decision)
                        result = await _run_tool(pool, lease, run_id, span, cp, tools, index, call)
                    else:
                        entry = recorded.get(f"{cp.step}:{index}")
                        if (
                            not entry
                            or call.name not in tools
                            or entry["tool"] != call.name
                            or entry["args"] != call.args
                        ):
                            span.status = "error"
                            span.output = {"error": "replay_mismatch"}
                            return _failed(
                                "replay_mismatch",
                                f"Unrecorded {call.name} at step {cp.step}, call {index}",
                            )
                        span.status = "ok" if entry["ok"] else "error"
                        span.attrs["case_replay"] = True
                        result = ToolResultMessage(call, entry["result"])
                    span.output = result.result
                cp.messages.append(result)
            await save()
            continue

        if cp.step >= version["max_steps"]:
            return _failed(
                "max_steps_exceeded", f"No valid answer within {version['max_steps']} steps"
            )
        # The key is looked up for every turn: a rotated key applies now, and a deleted
        # one stops the run here instead of failing mid-call.
        try:
            resolved = await models.resolve(
                pool, project=project, user=creator, ref=ref, is_demo=lease.is_demo
            )
            if resolved.funding != "free":
                await budget.check_project_cap(pool, project)
        except ModelUnavailable as exc:
            return _failed(exc.code, str(exc))
        except SpendLimitExceeded as exc:
            return _failed("spend_cap", str(exc))
        used["key_scope"] = resolved.key_scope
        paid = resolved.funding != "free"
        cp.step += 1
        async with spans.span(
            kind="llm",
            name=f"llm.{ref.provider}",
            input={"step": cp.step, "messages": len(cp.messages)},
        ) as llm:
            llm.attrs = {
                "model": ref.model,
                "model_ref": str(ref),
                "provider": ref.provider,
                "step": cp.step,
                **({"key_scope": resolved.key_scope} if resolved.key_scope else {}),
            }
            reservation = None
            try:
                if resolved.funding == "server":
                    reservation = await budget.reserve(pool, lease, str(ref), remaining)
                if paid:
                    # Persist before dispatch so a lost worker cannot restore unknown usage.
                    llm.attrs["reserved_tokens"] = remaining
                    async with fenced(pool, lease) as conn:
                        await conn.execute(
                            "UPDATE spans SET attrs=attrs || %s WHERE id=%s AND run_id=%s",
                            (Jsonb(llm.attrs), llm.id, run_id),
                        )
                async with asyncio.timeout(get_settings().model_call_timeout_seconds):
                    turn = await resolved.client.generate(
                        remaining_tokens=remaining,
                        model=ref.model,
                        system=version["system_prompt"],
                        messages=cp.messages,
                        tools=specs,
                    )
            except TimeoutError:
                llm.status = "error"
                llm.attrs["error"] = "model_timeout"
                return _failed(
                    "model_timeout", "The model call exceeded its deadline. Try again later."
                )
            except ModelError as exc:
                llm.status = "error"
                llm.attrs["error"] = str(exc)[:300]
                llm.attrs["error_code"] = exc.code
                if isinstance(exc, SpendLimitExceeded):
                    return _failed("spend_cap", str(exc))
                if isinstance(exc, BudgetExceeded):
                    llm.attrs.pop("reserved_tokens", None)
                    async with fenced(pool, lease) as conn:
                        await conn.execute(
                            "UPDATE spans SET attrs=attrs-'reserved_tokens'"
                            " WHERE id=%s AND run_id=%s",
                            (llm.id, run_id),
                        )
                    await budget.settle(pool, lease, reservation, Decimal(0))
                    return _failed("budget_exceeded", str(exc))
                return _failed(exc.code, str(exc))

            llm.cost_usd = cost_usd(str(ref), turn.usage)
            llm.output = {
                "text": turn.text,
                "tool_calls": [{"name": c.name, "args": c.args} for c in turn.tool_calls],
            }
            llm.attrs.update(
                model=turn.model,
                cached_input_tokens=turn.usage.cached_input_tokens,
                price_known=llm.cost_usd is not None,
            )
            if turn.ttft_ms is not None:
                llm.attrs["ttft_ms"] = turn.ttft_ms
            llm.input_tokens = turn.usage.input_tokens + turn.usage.cached_input_tokens
            llm.output_tokens = turn.usage.output_tokens
        await budget.settle(pool, lease, reservation, llm.cost_usd)
        if paid:
            await budget.record_project_spend(pool, lease, project, llm.cost_usd)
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
                if cp.output_retries >= MAX_OUTPUT_RETRIES or cp.step >= version["max_steps"]:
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
    span: Span,
    cp: Checkpoint,
    tools: dict[str, Tool],
    index: int,
    call: ToolCall,
) -> ToolResultMessage:
    tool = tools.get(call.name)
    span.status = "error"
    if tool is None:
        return ToolResultMessage(call, {"error": "tool_not_available", "tool": call.name})
    span.attrs["risk"] = tool.risk

    prior = await executions.begin(pool, lease, run_id, cp.step, index, call)
    if prior.state == "done" and prior.result is not None:
        span.attrs["replayed"] = True
        span.status = "ok" if prior.ok else "error"
        return ToolResultMessage(call, prior.result)
    if prior.state == "unknown":
        span.attrs["outcome_unknown"] = True
    if span.attrs["approval"] == "invalid_args":
        result = {"error": "invalid_args", "tool": call.name}
    elif tool.risk == "high" and span.attrs["approval"] != "approved":
        result = {"error": "not_approved", "tool": call.name}
    elif prior.state == "unknown" and tool.risk == "high":
        result = {
            "error": "outcome_unknown",
            "tool": call.name,
            "message": "The worker stopped while this call was running. It was not"
            " retried; check its effect before calling it again.",
        }
    else:
        try:
            result = tool.run(call.args)
            span.status = "ok"
        except ToolArgsError as exc:
            result = {"error": "invalid_args", "details": exc.errors}
        except Exception as exc:
            log.exception("tool %s failed", call.name)
            result = {"error": "tool_failed", "message": type(exc).__name__}
    await executions.finish(pool, lease, run_id, cp.step, index, result, span.status == "ok")
    return ToolResultMessage(call, result)
