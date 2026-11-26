"""`search_runbooks`: keyword search over the demo IT runbooks.

Deliberately simple (term overlap, title weighted double): the point of the demo
is the agent loop and its trace, not retrieval. Conduit is where retrieval gets
serious; Tracebase mounts it over MCP later.
"""

import re

from pydantic import BaseModel, Field

RUNBOOKS: list[dict[str, str]] = [
    {
        "id": "rb_vpn_auth",
        "title": "VPN: authentication failed",
        "body": "Check the user's VPN client version, then reset their VPN certificate from the "
        "device portal. If MFA prompts never arrive, re-enrol the authenticator. Works from home "
        "and office networks.",
    },
    {
        "id": "rb_vpn_slow",
        "title": "VPN: connected but slow or dropping",
        "body": "Switch the client to the nearest gateway, check home router DNS settings, and "
        "confirm split tunnelling is on for video calls.",
    },
    {
        "id": "rb_password_self",
        "title": "Password reset for your own account",
        "body": "The user resets their own password at the self-service portal after an MFA "
        "check. Never reset a password on behalf of someone else from a ticket.",
    },
    {
        "id": "rb_account_locked",
        "title": "Account locked after failed logins",
        "body": "Locks clear after 30 minutes. If the user needs access now, verify identity by "
        "video call before unlocking. Check sign-in logs for attempts from unknown locations.",
    },
    {
        "id": "rb_mfa_new_phone",
        "title": "MFA: new phone or lost authenticator",
        "body": "Verify identity by video call, remove the old authenticator, and send a one-time "
        "enrolment link to the user's work email.",
    },
    {
        "id": "rb_printer_offline",
        "title": "Printer shows offline",
        "body": "Power-cycle the printer, confirm it is on the office wifi, then remove and re-add "
        "it on the laptop.",
    },
    {
        "id": "rb_laptop_slow",
        "title": "Laptop slow or overheating",
        "body": "Check disk space and pending updates, close browser tabs, and run the hardware "
        "diagnostic. Replace the battery if health is below 60 percent.",
    },
    {
        "id": "rb_software_install",
        "title": "Install approved software",
        "body": "Approved apps install from the company app catalogue. Anything else needs a "
        "licence request and manager approval.",
    },
    {
        "id": "rb_phishing_report",
        "title": "Suspicious email or phishing",
        "body": "Do not click links. Report the email with the Report Phish button, then reset the "
        "password if any credentials were entered. Security is paged for any compromise.",
    },
]

STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "at",
        "be",
        "but",
        "by",
        "can't",
        "cannot",
        "for",
        "from",
        "i",
        "i'm",
        "in",
        "is",
        "it",
        "it's",
        "my",
        "of",
        "on",
        "or",
        "since",
        "so",
        "the",
        "this",
        "to",
        "was",
        "with",
    }
)


def _terms(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS and len(t) > 1]


class SearchRunbooksArgs(BaseModel):
    query: str = Field(min_length=1, max_length=500, description="Keywords from the ticket")
    limit: int = Field(default=3, ge=1, le=5, description="How many results to return")


def search_runbooks(args: SearchRunbooksArgs) -> dict[str, object]:
    query = set(_terms(args.query))
    scored = []
    for rb in RUNBOOKS:
        title, body = set(_terms(rb["title"])), set(_terms(rb["body"]))
        score = 2 * len(query & title) + len(query & body)
        if score > 0:
            scored.append((score, rb))
    # Score descending; id breaks ties so results are stable.
    scored.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    return {
        "results": [
            {"id": rb["id"], "title": rb["title"], "snippet": rb["body"][:160], "score": score}
            for score, rb in scored[: args.limit]
        ]
    }
