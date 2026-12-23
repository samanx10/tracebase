"""The agent loop: model call, tool calls, repeat, until a valid answer or a limit.

What counts as a valid answer is the version's output contract (app/runtime/output.py):
a TriageResult by default, any text, or JSON matching a schema.

Stoppable. Before each model turn and each batch of tool calls the loop checks whether
someone cancelled the run (or its eval), and ends it as `cancelled` if so.

Durable. A worker runs it under a job lease (app/queue.py). The conversation is
checkpointed after every model turn and every batch of tool calls; tool calls are
recorded by their place in the run (app/runtime/executions.py). If the worker dies,
the next one to claim the job resumes from the checkpoint: finished tool calls are
replayed from the record, not run again, and spans the dead worker left open are
closed as `worker_lost`. Run totals are summed from the spans at the end, so a model
call that was billed before a crash still counts.
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from psycopg import InterfaceError, OperationalError
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout
from pydantic import ValidationError

from app import notify
from app.conduit import ConduitHub, ConduitUnavailable, model_name, remote_name, run_context
from app.conduit.client import Hold
from app.conduit.holds import park as park_conduit_hold
from app.config import get_settings
from app.db import DbPool, one
from app.queue import Lease, LeaseLost, fenced
from app.runtime import budget, checkpoint, executions
from app.runtime.approval import ApprovalPending, review
from app.runtime.checkpoint import Checkpoint
from app.runtime.model import (
    RETRYABLE_CODES,
    BudgetExceeded,
    ModelError,
    ModelRouter,
    ModelTimeout,
    ModelTurn,
    ModelUnavailable,
    SpendLimitExceeded,
    ToolCall,
    ToolResultMessage,
    ToolSpec,
    UserMessage,
)
from app.runtime.output import parse_output, retry_hint
from app.runtime.pricing import cost_usd
from app.runtime.providers import ModelRef, model_ref
from app.runtime.retry import ProviderRetry, run_retry_allowed
from app.runtime.spans import Span, SpanWriter
from app.runtime.termination import cancel_requested, run_totals
from app.tools import REGISTRY, Tool, ToolArgsError, ToolContext

log = logging.getLogger(__name__)

# One chance to fix a malformed final answer before the run fails.
MAX_OUTPUT_RETRIES = 1


@dataclass
class Outcome:
    status: str  # succeeded | failed | cancelled
    output: Any = None
    error_code: str | None = None
    error_message: str | None = None


def _failed(code: str, message: str) -> Outcome:
    return Outcome("failed", error_code=code, error_message=message[:500])


CANCELLED = Outcome("cancelled", error_code="cancelled", error_message="Cancelled")


def seed_message(run_input: Any) -> str:
    """The run's input as the conversation's first message.

    `{"ticket": ...}` (every run before generic input, and the `ticket` alias) keeps
    its original wording, so old cases replay and cache exactly as before. `{"input":
    ...}` holds a string, sent as is, or an object, sent as pretty JSON. Anything else
    is sent as JSON.
    """
    if isinstance(run_input, dict):
        if "input" in run_input:
            value = run_input["input"]
        elif set(run_input) == {"ticket"} and isinstance(run_input["ticket"], str):
            return f"Ticket:\n{run_input['ticket']}"
        else:
            value = run_input
    else:
        value = run_input
    if isinstance(value, str):
        return value
    return json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True)


@dataclass(frozen=True)
class RemoteTool:
    """A Conduit tool as the version snapshotted it. Conduit decides risk and approval."""

    spec: ToolSpec
    remote: str
    risk: str


def conduit_tools(version: dict[str, Any]) -> dict[str, RemoteTool]:
    """The version's Conduit tools by model-facing name (`conduit__<tool>`)."""
    out: dict[str, RemoteTool] = {}
    for name, snap in (version.get("tool_specs") or {}).items():
        if name not in version["tools"]:
            continue
        spec = ToolSpec(model_name(name), snap.get("description", ""), snap["parameters"])
        out[spec.name] = RemoteTool(spec, remote_name(name), snap.get("risk", "high"))
    return out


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
        # Every column: newer ones (output_schema) are read with .get(), so this works
        # whichever migrations a deployment has.
        cur = await conn.execute(
            "SELECT * FROM agent_versions WHERE id = %s", (claimed["version_id"],)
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
        cp = Checkpoint(root, messages=[UserMessage(seed_message(claimed["input"]))])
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
    except (
        LeaseLost,
        ApprovalPending,
        ProviderRetry,
        OperationalError,
        InterfaceError,
        PoolTimeout,
    ):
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
        if outcome.status == "failed" and not lease.eval_id:
            await notify.run_failed(conn, run_id)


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
    remote = conduit_tools(version)
    specs = [t.spec for t in tools.values()] + [r.spec for r in remote.values()]

    async def save() -> None:
        async with fenced(pool, lease) as conn:
            await checkpoint.save(conn, run_id, cp)

    async def cancelled() -> bool:
        async with fenced(pool, lease) as conn:
            return await cancel_requested(conn, run_id)

    while True:
        # Before every model turn and every batch of tool calls.
        if await cancelled():
            return CANCELLED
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
            timed_out: str | None = None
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
                            if decision["approval"] == "cancelled":
                                # Cancelled since the check above: nothing was held.
                                return CANCELLED
                rtool = remote.get(call.name)
                if rtool and recorded is None and lease.eval_id:
                    # Evals replay recorded Conduit calls only: none is ever made live, so an
                    # eval leaves no audit rows and no held calls in Conduit.
                    recorded = {}
                held: Hold | None = None
                async with spans.span(
                    kind="tool", name=f"tool.{call.name}", input=call.args
                ) as span:
                    if recorded is None and rtool is not None:
                        result, held = await _run_remote(
                            pool,
                            lease,
                            run_id,
                            span,
                            cp,
                            rtool,
                            index,
                            call,
                            models.conduit,
                            project,
                        )
                    elif recorded is None:
                        span.attrs.update(decision)
                        result = await _run_tool(pool, lease, run_id, span, cp, tools, index, call)
                        if span.attrs.get("error") == "tool_timeout":
                            timed_out = call.name
                    else:
                        known = call.name in tools or call.name in remote
                        match = replay_match(recorded, cp.step, index, call) if known else None
                        if match is not None:
                            how, entry = match
                            span.status = "ok" if entry["ok"] else "error"
                            span.attrs.update(case_replay=True, replay=how)
                            if rtool is not None:
                                span.attrs["source"] = "conduit"
                            result = ToolResultMessage(call, entry["result"])
                        elif tool is not None and tool.risk == "low" and rtool is None:
                            # A low-risk local tool is a read: running it for real is safe,
                            # and a reworded query shouldn't block the gate. The gate
                            # reports it as a change.
                            span.attrs.update(approval="auto", replay="live_fallback")
                            result = await _run_tool(
                                pool, lease, run_id, span, cp, tools, index, call
                            )
                            if span.attrs.get("error") == "tool_timeout":
                                timed_out = call.name
                        else:
                            # High-risk and Conduit tools replay strictly: never live in an eval.
                            span.status = "error"
                            span.output = {"error": "replay_mismatch"}
                            return _failed(
                                "replay_mismatch",
                                f"Unrecorded {call.name} at step {cp.step}, call {index}",
                            )
                    span.output = result.result
                if held is not None:
                    await park_conduit_hold(pool, lease, cp, index, call, held, hub=models.conduit)
                cp.messages.append(result)
                if timed_out is not None:
                    await save()
                    return _failed(
                        "tool_timeout",
                        f"{timed_out} ran past its {get_settings().tool_timeout_seconds:g} s"
                        " limit. Its effect, if any, is unknown.",
                    )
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
        retry: ProviderRetry | None = None
        turn: ModelTurn | None = None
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
                timeout = ModelTimeout("The model call exceeded its deadline. Try again later.")
                # Our deadline, not the provider's answer: usage is unknown, the
                # reservation stays, and only an unpaid call is retried in this run.
                retry = _retry(lease, timeout, paid=paid)
                if retry is None:
                    return _failed(timeout.code, str(timeout))
                llm.attrs["will_retry"] = True
            except ModelError as exc:
                llm.status = "error"
                llm.attrs["error"] = str(exc)[:300]
                llm.attrs["error_code"] = exc.code
                if exc.retry_after is not None:
                    llm.attrs["retry_after_s"] = exc.retry_after
                if isinstance(exc, SpendLimitExceeded):
                    return _failed("spend_cap", str(exc))
                refused = isinstance(exc, BudgetExceeded) or exc.status is not None
                if refused and paid:
                    # Refused before generating (budget, or an HTTP error status):
                    # nothing was billed, so the reservation is released.
                    llm.attrs.pop("reserved_tokens", None)
                    async with fenced(pool, lease) as conn:
                        await conn.execute(
                            "UPDATE spans SET attrs=attrs-'reserved_tokens'"
                            " WHERE id=%s AND run_id=%s",
                            (llm.id, run_id),
                        )
                    await budget.settle(pool, lease, reservation, Decimal(0))
                if isinstance(exc, BudgetExceeded):
                    return _failed("budget_exceeded", str(exc))
                retry = _retry(lease, exc, paid=paid)
                if retry is None:
                    return _failed(exc.code, str(exc))
                llm.attrs["will_retry"] = True
            else:
                _record_turn(llm, ref, turn)
        if retry is not None:
            # The run stays `running`; its job comes back after a backoff and resumes
            # from the last checkpoint (this turn is asked again).
            raise retry
        assert turn is not None  # every other branch above returned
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
            parsed = parse_output(version, turn.text)
            if parsed.ok:
                return Outcome("succeeded", output=parsed.value)
            problem = parsed.message or "invalid answer"
            if (
                not parsed.retryable
                or cp.output_retries >= MAX_OUTPUT_RETRIES
                or cp.step >= version["max_steps"]
            ):
                return _failed(parsed.error_code or "invalid_output", problem)
            cp.output_retries += 1
            cp.messages.append(UserMessage(retry_hint(version, problem)))
        # The turn is durable before any tool it asked for runs.
        await save()


def _record_turn(llm: Span, ref: ModelRef, turn: ModelTurn) -> None:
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


def _retry(lease: Lease, exc: ModelError, *, paid: bool) -> ProviderRetry | None:
    """A ProviderRetry for a standalone run whose failure is worth another try, else
    None (the run fails now). Eval trial runs never retry in-run: the eval retries the
    trial with a fresh run (app/runtime/evals.py)."""
    if lease.eval_id or exc.code not in RETRYABLE_CODES:
        return None
    if not run_retry_allowed(lease.retries, paid=paid, definitive=exc.status is not None):
        return None
    return ProviderRetry(exc.code, str(exc), exc.retry_after)


def replay_match(
    recorded: dict[str, dict[str, Any]], step: int, index: int, call: ToolCall
) -> tuple[str, dict[str, Any]] | None:
    """The recorded execution to replay for a call: the one at the same place in the
    run if it is the same call (`exact`), else any recording of the same tool with the
    same arguments (`matched`), wherever it sat. None when nothing matches."""
    entry = recorded.get(f"{step}:{index}")
    if entry and entry["tool"] == call.name and entry["args"] == call.args:
        return "exact", entry
    for key in sorted(recorded):
        entry = recorded[key]
        if entry["tool"] == call.name and entry["args"] == call.args:
            return "matched", entry
    return None


async def _run_remote(
    pool: DbPool,
    lease: Lease,
    run_id: str,
    span: Span,
    cp: Checkpoint,
    tool: RemoteTool,
    index: int,
    call: ToolCall,
    hub: ConduitHub | None,
    project: str,
) -> tuple[ToolResultMessage, Hold | None]:
    """Calls a Conduit tool, or replays its recorded outcome. Never asks Tracebase's
    approval gate: Conduit decides, and a held call comes back as a Hold to park on."""
    span.attrs.update(source="conduit", risk=tool.risk, conduit_tool=tool.remote)
    span.status = "error"
    prior = await executions.begin(pool, lease, run_id, cp.step, index, call)
    if prior.state == "done" and prior.result is not None:
        span.attrs["replayed"] = True
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT external_call_id, decision, audit_id FROM approvals"
                " WHERE run_id = %s AND step = %s AND call_index = %s AND source = 'conduit'",
                (run_id, cp.step, index),
            )
            hold = await cur.fetchone()
        if hold:
            span.attrs.update(
                call_id=hold["external_call_id"],
                conduit_decision=hold["decision"],
                audit_id=hold["audit_id"],
            )
        span.status = "ok" if prior.ok else "error"
        return ToolResultMessage(call, prior.result), None
    # `unknown` (the worker died mid-call) is safe to send again: a read repeats, and a
    # write Conduit holds returns the same call_id while the hold is pending.
    if prior.state == "unknown":
        span.attrs["outcome_unknown"] = True

    result: dict[str, Any]
    ok = False
    connection = None
    try:
        if hub is None:
            raise ConduitUnavailable(
                "conduit_disabled",
                "Conduit tools are disabled on this server (TRACEBASE_SECRETS_KEY is unset).",
            )
        # W9: the agent's own Conduit identity if it has one, and the context Conduit
        # shows its approvers (run link, caller, idempotency key).
        context = await run_context(pool, run_id)
        connection = await hub.connection(pool, project, context.agent_id)
        if connection is None:
            raise ConduitUnavailable(
                "conduit_not_connected", "This project has no Conduit connection."
            )
        out = await hub.client.call(
            connection,
            tool.remote,
            call.args,
            meta=context.meta(cp.step, index),
            risk=tool.risk,
        )
    except ConduitUnavailable as exc:
        span.attrs["error"] = exc.code
        if exc.transient:
            # A hiccup, not an answer: never saved as a case's recorded outcome.
            span.attrs["conduit_transient"] = True
        if hub is not None and connection is not None:
            await hub.note(pool, connection, exc)
        result = {"error": exc.code, "message": exc.message, "tool": call.name}
    else:
        await hub.note(pool, connection, None)
        span.attrs.update(latency_ms=out.latency_ms, conduit_decision=out.decision)
        if out.audit_id is not None:
            span.attrs["audit_id"] = out.audit_id
        if out.hold is not None:
            # Held: the execution stays `started`; the poller writes its outcome.
            span.status = "ok"
            span.attrs.update(held=True, call_id=out.hold.call_id)
            return ToolResultMessage(call, out.result), out.hold
        result, ok = out.result, out.ok
    span.status = "ok" if ok else "error"
    await executions.finish(pool, lease, run_id, cp.step, index, result, ok)
    return ToolResultMessage(call, result), None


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
        context = ToolContext(
            run_id=run_id,
            step=cp.step,
            index=index,
            idempotency_key=f"{run_id}:{cp.step}:{index}",
        )
        limit = get_settings().tool_timeout_seconds
        try:
            # A thread, so a slow or blocking tool can't stall the event loop, and a
            # deadline, so it can't stall the run. A timed-out thread can't be killed:
            # it is left to finish, and its result is discarded.
            async with asyncio.timeout(limit):
                result = await asyncio.to_thread(tool.run, call.args, context)
            span.status = "ok"
        except TimeoutError:
            span.attrs["error"] = "tool_timeout"
            result = {
                "error": "tool_timeout",
                "tool": call.name,
                "message": f"The tool didn't finish within {limit:g} s.",
            }
        except ToolArgsError as exc:
            result = {"error": "invalid_args", "details": exc.errors}
        except Exception as exc:
            log.exception("tool %s failed", call.name)
            result = {"error": "tool_failed", "message": type(exc).__name__}
    await executions.finish(pool, lease, run_id, cp.step, index, result, span.status == "ok")
    return ToolResultMessage(call, result)
