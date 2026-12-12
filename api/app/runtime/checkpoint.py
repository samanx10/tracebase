"""Where a run resumes after its worker dies: the conversation so far, as JSON.

Messages are stored provider-neutral. The one exception is a provider's own message
object (AssistantMessage.provider_content): Gemini needs it sent back verbatim on the
next turn, because its parts carry thought signatures that can't be rebuilt from text.
It is stored tagged with its provider and restored to the SDK type on load.
"""

from dataclasses import dataclass, field
from typing import Any

from psycopg.types.json import Jsonb

from app.db import DbConn
from app.runtime.model import (
    AssistantMessage,
    Message,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)


@dataclass
class Checkpoint:
    root_span_id: str
    step: int = 0
    output_retries: int = 0
    messages: list[Message] = field(default_factory=list)


def _call(c: ToolCall) -> dict[str, Any]:
    return {"id": c.id, "name": c.name, "args": c.args}


def _uncall(d: dict[str, Any]) -> ToolCall:
    return ToolCall(id=d["id"], name=d["name"], args=d["args"])


def _provider(content: Any) -> dict[str, Any] | None:
    if content is None:
        return None
    from google.genai import types

    if isinstance(content, types.Content):
        return {"kind": "gemini", "content": content.model_dump(mode="json", exclude_none=True)}
    raise TypeError(f"can't checkpoint provider content of type {type(content).__name__}")


def _unprovider(data: dict[str, Any] | None) -> Any:
    if data is None:
        return None
    if data["kind"] == "gemini":
        from google.genai import types

        # The SDK decodes the base64 thought signatures back to bytes.
        return types.Content.model_validate(data["content"])
    raise ValueError(f"unknown provider content kind {data['kind']!r}")


def encode(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if isinstance(m, UserMessage):
            out.append({"role": "user", "text": m.text})
        elif isinstance(m, AssistantMessage):
            out.append(
                {
                    "role": "assistant",
                    "text": m.text,
                    "tool_calls": [_call(c) for c in m.tool_calls],
                    "provider": _provider(m.provider_content),
                }
            )
        else:
            out.append({"role": "tool", "call": _call(m.call), "result": m.result})
    return out


def decode(data: list[dict[str, Any]]) -> list[Message]:
    out: list[Message] = []
    for d in data:
        if d["role"] == "user":
            out.append(UserMessage(d["text"]))
        elif d["role"] == "assistant":
            out.append(
                AssistantMessage(
                    d["text"],
                    tuple(_uncall(c) for c in d["tool_calls"]),
                    _unprovider(d.get("provider")),
                )
            )
        else:
            out.append(ToolResultMessage(_uncall(d["call"]), d["result"]))
    return out


def pending_calls(messages: list[Message]) -> list[tuple[int, ToolCall]]:
    """Tool calls the last model turn asked for that have no result yet, with their index."""
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if isinstance(m, AssistantMessage):
            done = sum(isinstance(r, ToolResultMessage) for r in messages[i + 1 :])
            return list(enumerate(m.tool_calls))[done:]
    return []


async def load(conn: DbConn, run_id: str) -> Checkpoint | None:
    cur = await conn.execute(
        "SELECT root_span_id, step, output_retries, messages FROM run_checkpoints"
        " WHERE run_id = %s",
        (run_id,),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    return Checkpoint(
        root_span_id=row["root_span_id"],
        step=row["step"],
        output_retries=row["output_retries"],
        messages=decode(row["messages"]),
    )


async def save(conn: DbConn, run_id: str, cp: Checkpoint) -> None:
    """Call inside a fenced transaction: a worker that lost its lease must not save."""
    await conn.execute(
        "INSERT INTO run_checkpoints (run_id, root_span_id, step, output_retries, messages)"
        " VALUES (%s, %s, %s, %s, %s)"
        " ON CONFLICT (run_id) DO UPDATE SET step = EXCLUDED.step,"
        " output_retries = EXCLUDED.output_retries, messages = EXCLUDED.messages,"
        " updated_at = now()",
        (run_id, cp.root_span_id, cp.step, cp.output_retries, Jsonb(encode(cp.messages))),
    )
