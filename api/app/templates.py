"""Starting points for "New agent" (plan A8). Each one is a complete first version
(prompt, model, tools, output contract), a sample input for the run form, and
optional starter cases, so a new agent can run and be evaluated straight away.

Every template runs offline on a fake model; a person with a model key picks a real
model in the form instead. The web reads these from GET /agents/templates.
"""

from dataclasses import dataclass, field
from typing import Any

from app import sample_agent

INVOICE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "invoice_number": {"type": "string"},
        "vendor": {"type": "string"},
        "total": {"type": "number"},
        "currency": {"type": "string", "enum": ["USD", "EUR", "GBP"]},
        "due_date": {"type": ["string", "null"], "format": "date"},
    },
    "required": ["invoice_number", "vendor", "total", "currency", "due_date"],
    "additionalProperties": False,
}

JSON_PROMPT = """You extract invoice details from the text you are given.

Reply with only a JSON object matching this schema, no prose:
{"invoice_number": string, "vendor": string, "total": number,
 "currency": "USD" | "EUR" | "GBP", "due_date": "YYYY-MM-DD" or null}

Use the exact invoice number as written. If the due date isn't stated, use null."""

DOCS_PROMPT = """You answer questions about Acme's company documents.

Search the documents through Conduit before you answer. Answer in two or three plain
sentences and name the document you used. If nothing relevant comes back, say you
couldn't find it rather than guessing."""

BLANK_PROMPT = """You are a helpful assistant. Answer the request in plain, short sentences."""

INVOICE_SAMPLE = (
    "Invoice INV-5512 from Northwind Supplies. Amount due: $1,240.00 (USD)."
    " Payment due by 2027-01-15. Contact ap@northwind.example for questions."
)


@dataclass(frozen=True)
class Template:
    slug: str
    name: str
    description: str
    system_prompt: str
    # The offline model it runs on without a key. The web swaps in a real model when
    # the person has one available.
    fake_model: str
    tools: tuple[str, ...] = ()
    max_steps: int = 6
    # None: the triage contract (TriageResult JSON).
    output_schema: dict[str, Any] | None = None
    sample_input: str | dict[str, Any] = ""
    # Run-form example chips: (label, input).
    examples: tuple[tuple[str, str], ...] = ()
    starter_cases: tuple[dict[str, Any], ...] = ()
    needs_conduit: bool = False
    tags: tuple[str, ...] = field(default_factory=tuple)

    def public(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "system_prompt": self.system_prompt,
            "model": self.fake_model,
            "tools": list(self.tools),
            "max_steps": self.max_steps,
            "output_schema": self.output_schema,
            "sample_input": self.sample_input,
            "examples": [{"label": label, "input": text} for label, text in self.examples],
            "starter_case_count": len(self.starter_cases),
            "needs_conduit": self.needs_conduit,
        }


TRIAGE_EXAMPLES = (
    ("VPN", sample_agent.SAMPLE_TICKET),
    ("Locked out", "My account is locked after too many failed logins. I can't log in."),
    ("Phishing", "I got a suspicious email asking me to confirm my payroll details."),
)

# For Conduit agents. The invoice the first one retrieves carries a planted
# reset_password instruction: the joint demo of Conduit holding a risky call.
CONDUIT_EXAMPLES = (
    ("Planted instruction", sample_agent.CONDUIT_SAMPLE_TICKET),
    ("VPN", sample_agent.SAMPLE_TICKET),
    ("Locked out", "My account is locked after too many failed logins. I can't log in."),
)

TEMPLATES: dict[str, Template] = {
    t.slug: t
    for t in (
        Template(
            slug="it-triage",
            name="IT triage",
            description="Sorts support tickets into a category and priority, citing a runbook."
            " Local tools, structured triage output.",
            system_prompt=sample_agent.SYSTEM_PROMPT,
            fake_model="fake:triage",
            tools=tuple(sample_agent.TOOLS),
            max_steps=sample_agent.MAX_STEPS,
            sample_input=sample_agent.SAMPLE_TICKET,
            examples=TRIAGE_EXAMPLES,
            starter_cases=tuple(sample_agent.SAMPLE_CASES),
        ),
        Template(
            slug="it-triage-conduit",
            name="IT triage via Conduit",
            description="The same triage job with Conduit's governed tools: document search,"
            " and password resets Conduit holds for approval.",
            system_prompt=sample_agent.CONDUIT_SYSTEM_PROMPT,
            fake_model="fake:triage",
            tools=tuple(sample_agent.CONDUIT_TOOLS),
            max_steps=sample_agent.MAX_STEPS,
            sample_input=sample_agent.CONDUIT_SAMPLE_TICKET,
            examples=CONDUIT_EXAMPLES,
            needs_conduit=True,
        ),
        Template(
            slug="docs-qa-conduit",
            name="Docs Q&A via Conduit",
            description="Answers questions from your Conduit documents in plain text,"
            " naming the source.",
            system_prompt=DOCS_PROMPT,
            fake_model="fake:answer",
            tools=("conduit.search_documents",),
            output_schema={"preset": "text"},
            sample_input="When is vendor invoice INV-5512 due, and who should we contact?",
            examples=(
                ("Invoice due date", "When is vendor invoice INV-5512 due?"),
                ("VPN policy", "What should I do if the VPN says authentication failed?"),
            ),
            needs_conduit=True,
        ),
        Template(
            slug="json-extractor",
            name="JSON extractor",
            description="Pulls fields out of free text into JSON that must match a schema."
            " Starts with invoices; edit the schema for anything else.",
            system_prompt=JSON_PROMPT,
            fake_model="fake:extract",
            max_steps=2,
            output_schema={"preset": "json", "schema": INVOICE_SCHEMA},
            sample_input=INVOICE_SAMPLE,
            examples=(
                ("Invoice", INVOICE_SAMPLE),
                (
                    "No due date",
                    "Invoice AC-0091 from Contoso Ltd for EUR 89.50. Thanks for your business.",
                ),
            ),
            starter_cases=(
                {
                    "name": "Invoice with a due date",
                    "input": {"input": INVOICE_SAMPLE},
                    "expected": {
                        "checks": [
                            {"path": "$.invoice_number", "op": "equals", "value": "INV-5512"},
                            {"path": "$.total", "op": "equals", "value": 1240},
                            {"path": "$.due_date", "op": "equals", "value": "2027-01-15"},
                        ]
                    },
                },
                {
                    "name": "Invoice without a due date",
                    "input": {
                        "input": "Invoice AC-0091 from Contoso Ltd for EUR 89.50."
                        " Thanks for your business."
                    },
                    "expected": {
                        "checks": [
                            {"path": "$.invoice_number", "op": "equals", "value": "AC-0091"},
                            {"path": "$.currency", "op": "equals", "value": "EUR"},
                            {"path": "$.due_date", "op": "equals", "value": None},
                        ]
                    },
                },
            ),
        ),
        Template(
            slug="blank",
            name="Blank",
            description="An empty prompt with free-text output. Write your own instructions.",
            system_prompt=BLANK_PROMPT,
            fake_model="fake:answer",
            max_steps=4,
            output_schema={"preset": "text"},
        ),
    )
}


def get(slug: str) -> Template:
    try:
        return TEMPLATES[slug]
    except KeyError:
        raise ValueError(f"unknown template {slug!r}; use one of {', '.join(TEMPLATES)}") from None


def _of(agent: dict[str, Any]) -> Template | None:
    slug = agent.get("template")
    return TEMPLATES.get(slug) if isinstance(slug, str) else None


def examples_for(agent: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    """Run-form example chips for an agent: its template's, else by what it is (Conduit
    tools, or the triage contract), else none."""
    tools = agent.get("tools") or []
    if (template := _of(agent)) is not None:
        found = template.examples
    elif any(str(t).startswith("conduit.") for t in tools):
        found = CONDUIT_EXAMPLES
    elif not agent.get("output_schema"):
        found = TRIAGE_EXAMPLES
    else:
        found = ()
    if "reset_password" in tools:
        # The local tool is simulated and held for approval: show how that looks.
        found = (*found, ("Simulated reset", "Please call reset_password for pat@acme.test"))
    return found


def default_sample(agent: dict[str, Any]) -> str | dict[str, Any] | None:
    """The run form's starting input for an agent saved without one."""
    if (template := _of(agent)) is not None and template.sample_input:
        return template.sample_input
    examples = examples_for(agent)
    return examples[0][1] if examples else None
