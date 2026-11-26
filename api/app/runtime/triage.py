"""The structured result the IT-triage agent must return, and how its text is parsed."""

import json
import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError


class TriageResult(BaseModel):
    category: Literal["access", "network", "hardware", "software", "security", "other"]
    priority: Literal["P1", "P2", "P3", "P4"]
    runbook_id: str | None = Field(description="The runbook used, or null if none applies")
    summary: str = Field(min_length=1, max_length=400)
    action: Literal["resolve", "escalate"]


class InvalidOutput(Exception):
    pass


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def parse_triage(text: str | None) -> TriageResult:
    """Accepts a bare JSON object, optionally inside a ```json fence. Anything else is invalid."""
    if not text or not text.strip():
        raise InvalidOutput("empty answer")
    body = text.strip()
    fenced = _FENCE.match(body)
    if fenced:
        body = fenced.group(1)
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise InvalidOutput(f"not JSON ({exc.msg})") from exc
    try:
        return TriageResult.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'value'}: {e['msg']}" for e in exc.errors()
        )
        raise InvalidOutput(problems) from exc


SCHEMA_HINT = json.dumps(TriageResult.model_json_schema(), separators=(",", ":"))
