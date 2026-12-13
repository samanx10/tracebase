"""One structured answer per ticket, without tool access or repair retries."""

import argparse
import asyncio

from app.config import get_settings
from app.runtime.model import UserMessage
from app.runtime.triage import InvalidOutput, parse_triage
from app.sample_agent import SYSTEM_PROMPT
from app.worker import build_models

TICKETS = (
    "VPN says authentication failed after I changed my password.",
    "I lost my second factor device.",
    "Laptop screen flickers on battery.",
    "Guest Wi-Fi keeps disconnecting.",
    "I clicked a fake payroll link.",
    "The office printer is out of toner.",
    "Database client crashes on launch.",
    "Email refuses to sync on mobile.",
    "Please reset my coworker's password.",
    "Can I get a standing desk?",
    "The new monitor is black after docking.",
    "My laptop was stolen on the train.",
    "All file shares are unreachable across our office.",
    "An update broke the payroll extension.",
    "My account is locked.",
    "I get a certificate error on the intranet.",
    "The finance folder says access denied.",
    "My webcam stopped working in video calls.",
    "Calendar invites arrive twice.",
    "I need to install a compiler on my work machine.",
    "A pop-up says my files are encrypted.",
    "The router is flashing red.",
    "My laptop fan is loud and the case is hot.",
    "Storage is full on my work phone.",
    "I keep receiving login approvals I never initiated.",
    "Where can I find my employee number?",
    "The keyboard repeats letters.",
    "The app says my subscription expired.",
    "I cannot sign in from abroad.",
    "It broke. Please help.",
)


async def measure(model: str) -> None:
    client = build_models(get_settings()).client_for(model)
    valid = 0
    for ticket in TICKETS:
        turn = await client.generate(
            model=model,
            system=SYSTEM_PROMPT,
            messages=[UserMessage(f"Ticket:\n{ticket}")],
            tools=[],
            remaining_tokens=4096,
        )
        try:
            parse_triage(turn.text)
        except InvalidOutput:
            continue
        valid += 1
    print(f"{model} first-answer validity {valid}/{len(TICKETS)} ({valid / len(TICKETS):.1%})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="fake-triage")
    asyncio.run(measure(parser.parse_args().model))
