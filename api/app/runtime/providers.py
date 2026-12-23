"""The provider catalogue and model references.

A model reference is `provider:model`, e.g. `anthropic:claude-sonnet-5-6`,
`openai:gpt-5-mini`, `gemini:gemini-3.5-flash`, `fake:triage`. Versions are
immutable and content-hashed, so names stored before providers existed are never
rewritten; they resolve through LEGACY aliases instead:

    fake-<name>    ->  fake:<name>
    gemini-<name>  ->  <legacy gemini provider>:gemini-<name>

The legacy gemini provider is `vertex` on a server with GOOGLE_CLOUD_PROJECT set
(exactly the old behaviour) and `gemini` (the user's AI Studio key) otherwise.
"""

import re
from dataclasses import dataclass
from typing import Literal

ProviderKind = Literal["offline", "byok", "server"]


@dataclass(frozen=True)
class ProviderInfo:
    id: str
    label: str
    kind: ProviderKind
    needs_base_url: bool
    # Offered in the version form; any other model id the provider serves also works.
    suggested_models: tuple[str, ...]
    # The cheapest suggested model: what "verify key" calls.
    verify_model: str | None


PROVIDERS: dict[str, ProviderInfo] = {
    p.id: p
    for p in (
        ProviderInfo(
            "fake", "Offline fake", "offline", False, ("triage", "extract", "answer"), None
        ),
        ProviderInfo(
            "anthropic",
            "Anthropic",
            "byok",
            False,
            (
                "claude-sonnet-5-6",
                "claude-opus-5-6",
                "claude-haiku-5-5",
                "claude-sonnet-5-5",
                "claude-opus-5-5",
                "claude-fable-5-2",
            ),
            "claude-haiku-5-5",
        ),
        ProviderInfo(
            "openai",
            "OpenAI or compatible",
            "byok",
            True,
            ("gpt-5-mini", "gpt-5", "gpt-5-nano"),
            "gpt-5-nano",
        ),
        ProviderInfo(
            "gemini",
            "Google Gemini (AI Studio)",
            "byok",
            False,
            ("gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash"),
            "gemini-3.5-flash-lite",
        ),
        ProviderInfo(
            "vertex",
            "Vertex AI (server)",
            "server",
            False,
            ("gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash"),
            None,
        ),
    )
}
BYOK_PROVIDERS = tuple(p.id for p in PROVIDERS.values() if p.kind == "byok")

# Model ids: provider-defined, so permissive. OpenRouter uses `/`, Ollama `:`.
MODEL_ID = r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,127}"
_CANONICAL = re.compile(rf"^(?P<provider>[a-z][a-z0-9_]{{0,31}}):(?P<model>{MODEL_ID})$")
_LEGACY = re.compile(r"^(?P<provider>fake|gemini)-(?P<rest>[a-z0-9.\-]+)$")


@dataclass(frozen=True)
class ModelRef:
    provider: str
    model: str

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"


def parse_model_ref(raw: str, *, legacy_gemini: str = "gemini") -> ModelRef:
    """The canonical reference for a stored or submitted model name.

    Raises ValueError, with a message fit for a 422, for anything else.
    """
    if m := _CANONICAL.match(raw):
        provider = m["provider"]
        if provider not in PROVIDERS:
            raise ValueError(
                f"unknown provider {provider!r}; use one of {', '.join(PROVIDERS)}"
                " as provider:model"
            )
        return ModelRef(provider, m["model"])
    if m := _LEGACY.match(raw):
        if m["provider"] == "fake":
            return ModelRef("fake", m["rest"])
        return ModelRef(legacy_gemini, raw)
    raise ValueError(
        "model must be provider:model, e.g. anthropic:claude-sonnet-5-6 or fake:triage"
    )


def legacy_gemini_provider(setting: str, google_cloud_project: str | None) -> str:
    if setting == "auto":
        return "vertex" if google_cloud_project else "gemini"
    return setting


def model_ref(raw: str) -> ModelRef:
    """parse_model_ref with this deployment's legacy gemini mapping."""
    from app.config import get_settings

    settings = get_settings()
    return parse_model_ref(
        raw,
        legacy_gemini=legacy_gemini_provider(
            settings.legacy_gemini_provider, settings.google_cloud_project
        ),
    )


def equivalent_names(raw: str) -> set[str]:
    """Every stored spelling that means the same model here: the name, its canonical
    reference, and the legacy alias that resolves to it."""
    try:
        ref = model_ref(raw)
    except ValueError:
        return {raw}
    names = {raw, str(ref)}
    legacy = f"{ref.provider}-{ref.model}" if ref.provider == "fake" else ref.model
    if _LEGACY.match(legacy) and model_ref(legacy) == ref:
        names.add(legacy)
    return names
