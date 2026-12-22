"""Model references, legacy aliases, redaction and the import boundary."""

import subprocess
import sys

import pytest

from app.config import get_settings
from app.runtime.provider_errors import redact
from app.runtime.providers import (
    ModelRef,
    equivalent_names,
    legacy_gemini_provider,
    model_ref,
    parse_model_ref,
)


@pytest.mark.parametrize(
    "raw,ref",
    [
        ("anthropic:claude-sonnet-5-6", ModelRef("anthropic", "claude-sonnet-5-6")),
        ("openai:meta-llama/llama-3.1-70b", ModelRef("openai", "meta-llama/llama-3.1-70b")),
        ("openai:llama3.1:8b", ModelRef("openai", "llama3.1:8b")),
        ("fake:triage", ModelRef("fake", "triage")),
        ("fake-triage", ModelRef("fake", "triage")),
        ("gemini-3.5-flash", ModelRef("gemini", "gemini-3.5-flash")),
        ("vertex:gemini-3.5-flash", ModelRef("vertex", "gemini-3.5-flash")),
    ],
)
def test_model_refs_parse(raw, ref):
    assert parse_model_ref(raw) == ref


@pytest.mark.parametrize("raw", ["mistral:large", "claude-sonnet", "openai:", "openai: x", ""])
def test_unknown_or_malformed_refs_are_refused(raw):
    with pytest.raises(ValueError):
        parse_model_ref(raw)


def test_legacy_gemini_keeps_vertex_where_a_gcp_project_is_set():
    assert legacy_gemini_provider("auto", "my-project") == "vertex"
    assert legacy_gemini_provider("auto", None) == "gemini"
    assert legacy_gemini_provider("gemini", "my-project") == "gemini"
    ref = parse_model_ref("gemini-3.5-flash", legacy_gemini="vertex")
    assert ref == ModelRef("vertex", "gemini-3.5-flash")


def test_equivalent_spellings(monkeypatch):
    assert equivalent_names("fake-triage") == {"fake-triage", "fake:triage"}
    assert equivalent_names("fake:triage") == {"fake-triage", "fake:triage"}
    assert equivalent_names("anthropic:claude-x") == {"anthropic:claude-x"}
    monkeypatch.setattr(get_settings(), "google_cloud_project", None)
    assert equivalent_names("gemini:gemini-3.5-flash") == {
        "gemini:gemini-3.5-flash",
        "gemini-3.5-flash",
    }
    # With Vertex as the legacy target, a gemini: (AI Studio) ref has no legacy spelling.
    monkeypatch.setattr(get_settings(), "google_cloud_project", "p")
    assert equivalent_names("gemini:gemini-3.5-flash") == {"gemini:gemini-3.5-flash"}
    assert model_ref("gemini-3.5-flash").provider == "vertex"


def test_versions_reject_unknown_providers_and_accept_spellings(client):
    body = {"name": "A", "slug": "a", "system_prompt": "p", "tools": []}
    res = client.post("/agents", json={**body, "model": "mistral:large"})
    assert res.status_code == 422 and "unknown provider" in res.text
    created = client.post("/agents", json={**body, "model": "fake:triage"})
    assert created.status_code == 201
    # The same version under the legacy spelling is recognised as identical.
    same = {"system_prompt": "p", "model": "fake-triage", "tools": [], "max_steps": 6}
    res = client.post(f"/agents/{created.json()['id']}/versions", json=same)
    assert res.status_code == 409 and "v1" in res.json()["detail"]


def test_redaction_scrubs_keys_and_key_shapes():
    key = "sk-proj-abcdefghijklmnopqrstuvwxyz0123"
    text = f"bad {key} or {key[:8]}***{key[-4:]}; AIzaSyA1234567890abcdef; Bearer t0k3n"
    out = redact(text, key)
    for leaked in (key, key[:8], key[-4:], "AIzaSyA1234567890abcdef", "t0k3n"):
        assert leaked not in out


def test_checkpoints_and_the_runtime_import_no_provider_sdk():
    code = (
        "import sys, app.runtime.checkpoint, app.runtime.agent, app.worker;"
        " bad = [m for m in ('google.genai', 'anthropic', 'openai') if m in sys.modules];"
        " sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
