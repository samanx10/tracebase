"""The IT-triage sample agent that "Load sample agent" creates."""

SLUG = "it-triage"
NAME = "IT triage"
TOOLS = ["search_runbooks"]
MAX_STEPS = 6

SYSTEM_PROMPT = """You triage IT support tickets for Acme.

Search the runbooks before you answer, and cite the runbook you used.
Never take account actions. Escalate password resets for other people to a human.

Reply with only a JSON object, no prose:
{"category": "access|network|hardware|software|security|other",
 "priority": "P1|P2|P3|P4",
 "runbook_id": "<id of the runbook you used, or null>",
 "summary": "<one sentence for the support engineer>",
 "action": "resolve|escalate"}"""

SAMPLE_TICKET = (
    "I can't connect to the VPN since this morning. It says authentication failed. "
    "I'm working from home and can't reach the file server."
)
