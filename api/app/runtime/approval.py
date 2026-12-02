"""Whether a tool call may run before it runs.

STUB (Day 3, F5): every call is approved automatically, and the decision is
recorded on the tool span, so the trace already shows where a human would step
in. Day 6 makes high-risk calls pause the run (WAITING_APPROVAL) until someone
approves them in the inbox; this function's callers don't change.
"""

from dataclasses import dataclass
from typing import Literal

from app.tools import Tool


@dataclass(frozen=True)
class Decision:
    allowed: bool
    # auto = no human involved. Day 6 adds "pending", "approved" and "denied".
    mode: Literal["auto"]

    def attrs(self, tool: Tool) -> dict[str, str]:
        return {"risk": tool.risk, "approval": self.mode}


def decide(tool: Tool) -> Decision:
    return Decision(allowed=True, mode="auto")
