"""A deterministic stand-in for an LLM, for offline development and tests.

It behaves like a well-prompted triage model: first it searches the runbooks with
the ticket text, then it answers with a TriageResult citing the best match. Same
input, same output, every time, so traces and evals are reproducible without a
network or a bill. It is labelled `fake-triage` everywhere it appears.

It reads two things from the system prompt, so a prompt change can make it better
or worse and the eval gate has something real to catch offline:
- it searches the runbooks only if the instructions mention runbooks;
- it only uses categories the prompt names (all of them if it names none).
Delete "security" from the sample prompt and phishing tickets become "other".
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


def allowed_categories(system: str) -> set[str] | None:
    """Categories the prompt names, or None when it names none (then all are allowed)."""
    named = {name for name, _ in CATEGORY_KEYWORDS if re.search(rf"\b{name}\b", system, re.I)}
    return named or None


def classify(ticket: str, allowed: set[str] | None = None) -> tuple[str, str]:
    text = ticket.lower()
    # Prefer the reported issue over identifiers quoted in a ticket. When the
    # identifier is the only clue, its words still provide a useful fallback.
    prose = re.sub(r"\b\w+_\w+\b", "", text)
    category = next(
        (
            name
            for source in (prose, text)
            for name, words in CATEGORY_KEYWORDS
            if (allowed is None or name in allowed) and any(w in source for w in words)
        ),
        "other",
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
        remaining_tokens: int,
    ) -> ModelTurn:
        prompt_text = system + "".join(_message_text(m) for m in messages)
        tool_names = {t.name for t in tools}
        searched = any(isinstance(m, ToolResultMessage) for m in messages)
        ticket = _ticket(messages)

        # The JSON example mentions a runbook even without a search instruction.
        instructions = system.partition("Reply with only a JSON object")[0]
        wants_search = re.search(r"\brunbooks?\b", instructions, re.I) is not None
        if "search_runbooks" in tool_names and wants_search and not searched:
            query = re.sub(r"\s+", " ", ticket.removeprefix("Ticket:")).strip()[:300]
            call = ToolCall(id="call_1", name="search_runbooks", args={"query": query})
            return ModelTurn(
                text=None,
                tool_calls=(call,),
                usage=Usage(_estimate_tokens(prompt_text), _estimate_tokens(json.dumps(call.args))),
                model=model,
            )

        # An explicit offline fixture exercises the approval path without an account service.
        target = re.search(
            r"\breset_password\s+(?:for\s+)?([\w.-]+@acme\.test)(?=$|\s|[.,!?](?:\s|$))",
            ticket,
            re.I,
        )
        if (
            "reset_password" in tool_names
            and target
            and not any(
                isinstance(m, ToolResultMessage) and m.call.name == "reset_password"
                for m in messages
            )
        ):
            call = ToolCall(id="call_reset", name="reset_password", args={"user": target[1]})
            return ModelTurn(
                text=None,
                tool_calls=(call,),
                usage=Usage(_estimate_tokens(prompt_text), _estimate_tokens(json.dumps(call.args))),
                model=model,
            )

        answer = json.dumps(self._answer(ticket, messages, allowed_categories(system)))
        return ModelTurn(
            text=answer,
            tool_calls=(),
            usage=Usage(_estimate_tokens(prompt_text), _estimate_tokens(answer)),
            model=model,
        )

    def _answer(
        self, ticket: str, messages: Sequence[Message], allowed: set[str] | None
    ) -> dict[str, object]:
        category, priority = classify(ticket, allowed)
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
        for message in messages:
            if isinstance(message, ToolResultMessage) and message.call.name == "reset_password":
                action = "escalate"
                if message.result.get("simulated"):
                    summary = (
                        "Reset simulated. A support engineer must handle any real account change."
                    )
                elif message.result.get("error") == "not_approved":
                    summary = "Reset denied. Escalate the ticket without changing the account."
                else:
                    summary = "Reset unconfirmed. Check the request before taking further action."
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
