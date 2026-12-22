"""One structured answer per ticket, without tool access or repair retries."""

import argparse
import asyncio
import os

from app.config import get_settings
from app.runtime.model import ModelClient, ProviderKey, UserMessage
from app.runtime.providers import ModelRef, model_ref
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


def _client(ref: ModelRef) -> ModelClient:
    """A static client (fake, vertex), or a BYOK one with the key from MODEL_API_KEY."""
    models = build_models(get_settings())
    static = models.static_client(ref.provider)
    if static is not None:
        return static
    factory = models.factory(ref.provider)
    if factory is None or "MODEL_API_KEY" not in os.environ:
        raise SystemExit(f"{ref.provider} needs MODEL_API_KEY (and MODEL_BASE_URL if compatible)")
    key = ProviderKey(
        api_key=os.environ["MODEL_API_KEY"],
        scope="personal",
        base_url=os.environ.get("MODEL_BASE_URL"),
        version=("bench", ref.provider, "personal", None, "env"),
    )
    return factory(key)


async def measure(model: str) -> None:
    ref = model_ref(model)
    client = _client(ref)
    valid = 0
    for ticket in TICKETS:
        turn = await client.generate(
            model=ref.model,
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
    print(f"{ref} first-answer validity {valid}/{len(TICKETS)} ({valid / len(TICKETS):.1%})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="fake:triage")
    asyncio.run(measure(parser.parse_args().model))
