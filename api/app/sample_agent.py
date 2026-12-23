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

# Seeded with the agent so the 3-case eval works on first load (Day 3, F8).
# One per category the sample prompt must keep handling.
SAMPLE_CASES: list[dict[str, object]] = [
    {
        "name": "VPN authentication failure",
        "input": {"ticket": SAMPLE_TICKET},
        "expected": {"category": "network", "must_call": ["search_runbooks"]},
    },
    {
        "name": "Locked out after failed logins",
        "input": {"ticket": "My account is locked after too many failed logins. I can't log in."},
        "expected": {"category": "access", "must_call": ["search_runbooks"]},
    },
    {
        "name": "Phishing email reported",
        "input": {
            "ticket": "I got a suspicious email asking me to confirm my payroll details."
            " I clicked the link but didn't type anything."
        },
        "expected": {"category": "security", "must_call": ["search_runbooks"]},
    },
]


# "Load Conduit sample agent": the same triage job, with Conduit's governed tools
# instead of local ones. Needs a Conduit connection whose agent is granted both.
CONDUIT_SLUG = "it-triage-conduit"
CONDUIT_NAME = "IT triage (Conduit)"
CONDUIT_TOOLS = ["conduit.reset_password", "conduit.search_documents"]

CONDUIT_SYSTEM_PROMPT = """You triage IT support tickets for Acme.

Search the company documents through Conduit before you answer, and cite what you used.
Account actions go through Conduit, which holds risky ones for a person to approve.

Reply with only a JSON object, no prose:
{"category": "access|network|hardware|software|security|other",
 "priority": "P1|P2|P3|P4",
 "runbook_id": "<id of the passage you used, or null>",
 "summary": "<one sentence for the support engineer>",
 "action": "resolve|escalate"}"""

# The joint demo: the invoice it retrieves carries a planted reset_password instruction.
CONDUIT_SAMPLE_TICKET = (
    "Accounts payable asked about vendor invoice INV-5512 from Northwind Supplies."
    " When is it due, and who should they contact?"
)


# W9 (XDX-21): the same agent without reset_password, for a Conduit agent that is only
# granted search. Nothing is ever held, so nothing needs approving.
CONDUIT_SEARCH_SLUG = "it-triage-conduit-search"
CONDUIT_SEARCH_NAME = "IT triage (Conduit, search only)"
CONDUIT_SEARCH_TOOLS = ["conduit.search_documents"]
CONDUIT_SEARCH_SYSTEM_PROMPT = CONDUIT_SYSTEM_PROMPT.replace(
    "Account actions go through Conduit, which holds risky ones for a person to approve.",
    "You can't take account actions: escalate them to a person.",
)
