"""A deterministic stand-in for an LLM, for offline development and tests.

It behaves like a well-prompted triage model: first it searches the runbooks with
the ticket text, then it answers with a TriageResult citing the best match. Same
input, same output, every time, so traces and evals are reproducible without a
network or a bill. It is labelled `fake-triage` everywhere it appears.
"""

import json
import re
from collections.abc import Sequence

from app.runtime.model import (
    AssistantMessage,
    Message,
    ModelTurn,
    ToolCall,
    ToolResultMessage,
    ToolSpec,
    Usage,
    UserMessage,
)

# Default name; the client echoes whatever `fake-*` model it was asked for, so pricing
# can tell `fake-triage` (priced at zero) from an unpriced fake.
MODEL_NAME = "fake-triage"

# Ordered: the first matching category wins.
CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("security", ("phish", "suspicious", "malware", "virus", "hacked", "breach")),
    ("access", ("password", "login", "log in", "locked", "mfa", "2fa", "account", "sso")),
    ("network", ("vpn", "wifi", "wi-fi", "network", "internet", "dns", "connect")),
    ("hardware", ("laptop", "printer", "monitor", "keyboard", "battery", "screen")),
    ("software", ("install", "license", "crash", "update", "outlook", "excel", "app")),
]
URGENT = ("outage", "everyone", "whole team", "all users", "security", "phish", "breach")
BLOCKED = ("can't work", "cannot work", "blocked", "can't log in", "cannot log in", "can't connect")


def _estimate_tokens(text: str) -> int:
    # Roughly four characters per token; good enough for a labelled fake.
    return max(1, len(text) // 4)


def _ticket(messages: Sequence[Message]) -> str:
    first = next((m for m in messages if isinstance(m, UserMessage)), None)
    return first.text if first else ""


def classify(ticket: str) -> tuple[str, str]:
    text = ticket.lower()
    category = next(
        (name for name, words in CATEGORY_KEYWORDS if any(w in text for w in words)), "other"
    )
    if any(w in text for w in URGENT):
        priority = "P1"
    elif any(w in text for w in BLOCKED):
        priority = "P2"
    else:
        priority = "P3"
    return category, priority


class FakeModelClient:
    async def generate(
        self,
        *,
        model: str,
        system: str,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
    ) -> ModelTurn:
        prompt_text = system + "".join(_message_text(m) for m in messages)
        tool_names = {t.name for t in tools}
        searched = any(isinstance(m, ToolResultMessage) for m in messages)
        ticket = _ticket(messages)

        if "search_runbooks" in tool_names and not searched:
            query = re.sub(r"\s+", " ", ticket.removeprefix("Ticket:")).strip()[:300]
            call = ToolCall(id="call_1", name="search_runbooks", args={"query": query})
            return ModelTurn(
                text=None,
                tool_calls=(call,),
                usage=Usage(_estimate_tokens(prompt_text), _estimate_tokens(json.dumps(call.args))),
                model=model,
            )

        answer = json.dumps(self._answer(ticket, messages))
        return ModelTurn(
            text=answer,
            tool_calls=(),
            usage=Usage(_estimate_tokens(prompt_text), _estimate_tokens(answer)),
            model=model,
        )

    def _answer(self, ticket: str, messages: Sequence[Message]) -> dict[str, object]:
        category, priority = classify(ticket)
        results: list[dict[str, object]] = []
        for m in messages:
            if isinstance(m, ToolResultMessage) and m.call.name == "search_runbooks":
                results = list(m.result.get("results", []))
        top = results[0] if results else None
        action = "resolve" if top and priority != "P1" else "escalate"
        summary = (
            f"Matches runbook {top['id']}: {top['title']}."
            if top
            else "No runbook covers this ticket; a human needs to look at it."
        )
        return {
            "category": category,
            "priority": priority,
            "runbook_id": top["id"] if top else None,
            "summary": summary,
            "action": action,
        }


def _message_text(m: Message) -> str:
    if isinstance(m, UserMessage):
        return m.text
    if isinstance(m, AssistantMessage):
        return (m.text or "") + "".join(json.dumps(c.args) for c in m.tool_calls)
    return json.dumps(m.result)
