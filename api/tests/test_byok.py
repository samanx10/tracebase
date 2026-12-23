"""BYOK end to end: the key API, per-turn key resolution, spend, and evals across providers.

Provider clients here are scripted stand-ins built by the router's factories, except
in the redaction test, which runs the real OpenAI adapter against a local server.
"""

import logging
import os
from dataclasses import replace
from decimal import Decimal

import psycopg
import pytest

from app import worker
from app.config import get_settings
from app.keys import KeyStore, SecretBox, aad
from app.runtime.fake_model import FakeModelClient
from app.runtime.model import ModelAuthError, ModelRouter, ModelTurn, ProviderKey, Usage
from app.sample_agent import SAMPLE_CASES, SYSTEM_PROMPT, TOOLS
from tests.test_adapters import USAGE, chunk, openai_stream
from tests.test_durability import Model, sql
from tests.test_release_api import eval_of
from tests.test_runs_api import VALID, run, text_turn, tool_turn

KEY_A = "sk-personal-aaaaaaaaaaaaaaaa1111"
KEY_W = "sk-workspace-wwwwwwwwwwwwwww2222"


@pytest.fixture
def keys(client) -> KeyStore:
    store = KeyStore(SecretBox(os.urandom(32)))
    client.app.state.keys = store
    return store


class Seen:
    """Records which key served each model call."""

    def __init__(self) -> None:
        self.keys: list[str] = []


def use_provider(client, keys: KeyStore, model, seen: Seen, provider: str = "openai") -> None:
    def factory(key: ProviderKey):
        class Keyed:
            async def generate(self, **kw) -> ModelTurn:
                seen.keys.append(key.api_key)
                return await model.generate(**kw)

        return Keyed()

    client.app.state.models = ModelRouter(
        {"fake": FakeModelClient()}, factories={provider: factory}, keys=keys.resolve
    )


def put_key(client, provider: str, key: str, scope: str, **extra):
    return client.put(
        f"/settings/model-keys/{provider}", json={"key": key, "scope": scope, **extra}
    )


def agent(client, model: str = "openai:gpt-test", slug: str = "byok") -> str:
    body = {
        "name": "BYOK",
        "slug": slug,
        "system_prompt": SYSTEM_PROMPT,
        "model": model,
        "tools": TOOLS,
    }
    res = client.post("/agents", json=body)
    assert res.status_code == 201, res.text
    return res.json()["id"]


# ---------------------------------------------------------------- the key API


def test_keys_are_write_only_and_personal_keys_stay_personal(client, caller, keys):
    project, alice = caller.principal.workspace, caller.principal.sub
    assert put_key(client, "openai", KEY_A, "personal").status_code == 200
    res = put_key(client, "openai", KEY_W, "workspace")
    assert res.status_code == 200
    assert res.json() == {
        "provider": "openai",
        "scope": "workspace",
        "last4": "2222",
        "base_url": None,
        "set_by_you": True,
        "updated_at": res.json()["updated_at"],
    }
    listing = client.get("/settings/model-keys")
    assert KEY_A not in listing.text and KEY_W not in listing.text
    assert [(k["scope"], k["last4"]) for k in listing.json()["keys"]] == [
        ("workspace", "2222"),
        ("personal", "1111"),
    ]
    # Bob, same project: sees the workspace key only, and can't delete Alice's.
    caller.act_as(project=project, sub="user_bob")
    assert [k["scope"] for k in client.get("/settings/model-keys").json()["keys"]] == ["workspace"]
    assert client.delete("/settings/model-keys/openai?scope=personal").status_code == 404
    # Another project sees nothing.
    caller.act_as(project="prj_other", sub=alice)
    assert client.get("/settings/model-keys").json()["keys"] == []
    caller.act_as(project=project, sub=alice)
    assert client.delete("/settings/model-keys/openai?scope=personal").status_code == 204
    assert [k["scope"] for k in client.get("/settings/model-keys").json()["keys"]] == ["workspace"]
    stored = sql(client, "SELECT sealed_key FROM project_model_keys")
    assert all(KEY_W.encode() not in bytes(r["sealed_key"]) for r in stored)


def test_demo_sessions_read_but_never_write(client, caller, keys):
    caller.act_as(project=caller.principal.workspace, role="demo")
    for res in (
        put_key(client, "anthropic", KEY_A, "personal"),
        client.delete("/settings/model-keys/anthropic?scope=personal"),
        client.post("/settings/model-keys/anthropic/verify?scope=personal"),
        client.put("/settings/spend", json={"daily_spend_cap_usd": 5}),
    ):
        assert res.status_code == 403 and res.json()["code"] == "demo_read_only"
    assert client.get("/settings/model-keys").status_code == 200
    providers = client.get("/models/providers").json()["providers"]
    assert [p["id"] for p in providers if p["available"]] == ["fake"]


def test_without_a_secrets_key_byok_is_off_and_says_so(client):
    client.app.state.keys = None
    assert client.get("/settings/model-keys").json()["byok_enabled"] is False
    res = put_key(client, "openai", KEY_A, "personal")
    assert res.status_code == 503 and res.json()["code"] == "byok_disabled"


def test_insecure_dev_key_needs_its_flag():
    from app.config import Settings

    assert SecretBox.from_settings(Settings(tracebase_secrets_key=None)) is None
    box = SecretBox.from_settings(Settings(tracebase_insecure_dev_secrets=True))
    assert box is not None and box.insecure
    with pytest.raises(ValueError):
        SecretBox.from_settings(Settings(tracebase_secrets_key="not base64!"))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "provider,url,code",
    [
        ("anthropic", "https://api.example.com/v1", 422),  # only openai takes a base_url
        ("openai", "https://127.0.0.1/v1", 422),
        ("openai", "http://10.0.0.8/v1", 422),
        ("openai", "https://user:pw@api.example.com/v1", 422),
        ("openai", "ftp://api.example.com", 422),
    ],
)
def test_base_url_is_refused_for_private_or_odd_targets(client, keys, provider, url, code):
    res = put_key(client, provider, KEY_A, "workspace", base_url=url)
    assert res.status_code == code and res.json()["code"] == "invalid_base_url"


def test_private_base_url_allowed_when_the_operator_opts_in(client, keys, monkeypatch):
    monkeypatch.setattr(get_settings(), "model_base_url_allow_private", True)
    res = put_key(client, "openai", KEY_A, "workspace", base_url="http://127.0.0.1:11434/v1/")
    assert res.status_code == 200 and res.json()["base_url"] == "http://127.0.0.1:11434/v1"


def test_ciphertext_moved_to_another_row_does_not_open(client, caller, keys):
    assert put_key(client, "openai", KEY_W, "workspace").status_code == 200
    sql(
        client,
        "INSERT INTO project_model_keys (project_id, provider, scope, owner, sealed_key,"
        " last4, created_by, updated_by) SELECT 'prj_thief', provider, scope, owner,"
        " sealed_key, last4, 'x', 'x' FROM project_model_keys WHERE project_id = %s",
        caller.principal.workspace,
    )
    seen = Seen()
    use_provider(client, keys, Model(text_turn(VALID)), seen)
    caller.act_as(project="prj_thief")
    result = run(client, agent(client))
    assert result["error_code"] == "model_key_missing" and "decrypted" in result["error_message"]
    assert seen.keys == []
    assert aad("p", "openai", "personal", "u") != aad("p", "openai", "workspace", None)


# ---------------------------------------------------------------- resolution at run time


def test_personal_key_wins_then_workspace_and_scope_is_recorded(client, caller, keys):
    seen = Seen()
    use_provider(client, keys, Model(text_turn(VALID)), seen)
    put_key(client, "openai", KEY_A, "personal")
    put_key(client, "openai", KEY_W, "workspace")
    aid = agent(client)
    mine = run(client, aid)
    assert mine["status"] == "succeeded", mine
    assert (mine["provider"], mine["key_scope"]) == ("openai", "personal")
    llm = mine["spans"][1]
    assert llm["name"] == "llm.openai"
    assert (
        llm["attrs"]["key_scope"] == "personal" and llm["attrs"]["model_ref"] == "openai:gpt-test"
    )
    assert mine["cost_usd"] is None and llm["attrs"]["price_known"] is False  # unpriced: allowed
    caller.act_as(project=caller.principal.workspace, sub="user_bob")
    theirs = run(client, aid)
    assert theirs["key_scope"] == "workspace"
    assert seen.keys == [KEY_A, KEY_W]
    for detail in (mine, theirs):
        assert KEY_A not in str(detail) and KEY_W not in str(detail)


def test_no_key_ends_the_run_cleanly(client, keys, no_preflight):
    seen = Seen()
    use_provider(client, keys, Model(text_turn(VALID)), seen)
    result = run(client, agent(client))
    assert result["status"] == "failed" and result["error_code"] == "model_key_missing"
    assert "Settings" in result["error_message"]
    assert [s["kind"] for s in result["spans"]] == ["agent"] and seen.keys == []
    job = sql(client, "SELECT status, attempts FROM jobs WHERE run_id = %s", result["id"])
    assert job == [{"status": "done", "attempts": 1}]  # no retry loop


class Mutating:
    """Changes the stored key while the first turn is in flight."""

    def __init__(self, api_db: str, change):
        self.api_db = api_db
        self.change = change
        self.model = Model(tool_turn("search_runbooks", {"query": "vpn"}), text_turn(VALID))

    async def generate(self, **kw) -> ModelTurn:
        if self.model.calls == 0:
            with psycopg.connect(self.api_db, autocommit=True) as conn:
                self.change(conn)
        return await self.model.generate(**kw)


def test_rotation_applies_on_the_next_turn(client, caller, keys, api_db):
    project = caller.principal.workspace
    put_key(client, "openai", KEY_W, "workspace")
    new = "sk-rotated-rrrrrrrrrrrrrrrrr3333"

    def rotate(conn):
        sealed = keys.box.seal(new, aad(project, "openai", "workspace", None))
        conn.execute(
            "UPDATE project_model_keys SET sealed_key = %s, last4 = '3333',"
            " updated_at = clock_timestamp() WHERE project_id = %s",
            (sealed, project),
        )

    seen = Seen()
    use_provider(client, keys, Mutating(api_db, rotate), seen)
    assert run(client, agent(client))["status"] == "succeeded"
    assert seen.keys == [KEY_W, new]


def test_deleting_the_key_stops_the_run_at_its_next_turn(client, caller, keys, api_db):
    project = caller.principal.workspace
    put_key(client, "openai", KEY_W, "workspace")

    def delete(conn):
        conn.execute("DELETE FROM project_model_keys WHERE project_id = %s", (project,))

    seen = Seen()
    use_provider(client, keys, Mutating(api_db, delete), seen)
    result = run(client, agent(client))
    assert result["error_code"] == "model_key_missing" and len(seen.keys) == 1
    assert [s["status"] for s in result["spans"] if s["kind"] == "llm"] == ["ok"]


def test_provider_errors_are_redacted_everywhere(client, keys, httpserver, caplog, monkeypatch):
    monkeypatch.setattr(get_settings(), "model_base_url_allow_private", True)
    masked = f"{KEY_W[:8]}***{KEY_W[-4:]}"
    httpserver.expect_request("/v1/chat/completions").respond_with_json(
        {"error": {"message": f"Incorrect API key provided: {masked} ({KEY_W})"}}, status=401
    )
    res = put_key(client, "openai", KEY_W, "workspace", base_url=httpserver.url_for("/v1"))
    assert res.status_code == 200, res.text
    client.app.state.models = worker.build_models(get_settings(), keys)
    caplog.set_level(logging.DEBUG)
    result = run(client, agent(client))
    assert result["error_code"] == "model_auth_failed"
    rendered = str(result) + caplog.text + str(sql(client, "SELECT * FROM jobs"))
    for fragment in (KEY_W, KEY_W[:8], KEY_W[-4:] + ")", masked):
        assert fragment not in rendered
    verify = client.post("/settings/model-keys/openai/verify?scope=workspace&model=gpt-x")
    assert verify.json()["ok"] is False and verify.json()["code"] == "model_auth_failed"
    assert KEY_W not in verify.text and masked not in verify.text


def test_verify_reports_success_with_latency(client, keys):
    seen = Seen()
    use_provider(client, keys, Model(text_turn("OK")), seen)
    assert client.post("/settings/model-keys/openai/verify?scope=personal").status_code == 404
    put_key(client, "openai", KEY_A, "personal")
    body = client.post("/settings/model-keys/openai/verify?scope=personal").json()
    assert body["ok"] is True and body["model"] == "gpt-5-nano" and body["latency_ms"] >= 0
    assert seen.keys == [KEY_A]


def test_providers_endpoint_reflects_keys(client, keys):
    seen = Seen()
    use_provider(client, keys, Model(text_turn(VALID)), seen)
    before = {p["id"]: p for p in client.get("/models/providers").json()["providers"]}
    assert before["fake"]["available"] and not before["openai"]["available"]
    assert before["openai"]["needs_base_url"] and before["openai"]["unavailable_reason"]
    assert not before["vertex"]["available"]
    put_key(client, "openai", KEY_W, "workspace")
    after = {p["id"]: p for p in client.get("/models/providers").json()["providers"]}
    assert after["openai"]["available"]
    assert after["openai"]["keys"] == {"workspace": True, "personal": False}


# ---------------------------------------------------------------- spend


def test_daily_cap_blocks_paid_turns_and_unknown_cost_is_counted(client, caller, keys):
    seen = Seen()
    use_provider(client, keys, Model(text_turn(VALID)), seen)
    put_key(client, "openai", KEY_W, "workspace")
    aid = agent(client)
    assert run(client, aid)["status"] == "succeeded"
    today = client.get("/settings/spend").json()
    assert today["daily_spend_cap_usd"] is None
    assert today["today"]["unknown_cost_calls"] == 1 and today["today"]["known_usd"] == 0
    assert client.put("/settings/spend", json={"daily_spend_cap_usd": 0}).status_code == 422
    res = client.put("/settings/spend", json={"daily_spend_cap_usd": "0.50"})
    assert res.json()["daily_spend_cap_usd"] == 0.5
    sql(
        client,
        "UPDATE project_spend SET known_usd = 0.5 WHERE project_id = %s",
        caller.principal.workspace,
    )
    blocked = run(client, aid)
    assert blocked["error_code"] == "spend_cap" and len(seen.keys) == 1
    # Offline models are free and never capped.
    fake = agent(client, "fake:triage", slug="offline")
    assert run(client, fake)["status"] == "succeeded"
    client.put("/settings/spend", json={"daily_spend_cap_usd": None})
    assert run(client, aid)["status"] == "succeeded"


def test_priced_byok_turns_add_known_cost(client, keys):
    seen = Seen()
    priced = replace(text_turn(VALID), model="gpt-5-mini")
    use_provider(client, keys, Model(priced), seen)
    put_key(client, "openai", KEY_W, "workspace")
    shared = sql(client, "SELECT * FROM demo_spend ORDER BY day")
    result = run(client, agent(client, "openai:gpt-5-mini"))
    assert result["cost_usd"] > 0
    spent = client.get("/settings/spend").json()["today"]
    assert Decimal(str(spent["known_usd"])) == Decimal(str(result["cost_usd"]))
    # BYOK never touches the shared server reservation.
    assert sql(client, "SELECT * FROM demo_spend ORDER BY day") == shared


def test_priced_spend_reaching_the_cap_stops_the_next_run_before_dispatch(client, keys):
    seen = Seen()
    # One large priced turn (inside the run token budget) costs over a cent at gpt-5-mini prices.
    priced = replace(text_turn(VALID), model="gpt-5-mini", usage=Usage(20_000, 4_000))
    use_provider(client, keys, Model(priced), seen)
    put_key(client, "openai", KEY_W, "workspace")
    aid = agent(client, "openai:gpt-5-mini")
    first = run(client, aid)
    assert first["status"] == "succeeded" and first["cost_usd"] >= 0.01
    calls = len(seen.keys)
    # Today's priced spend already meets the cap, so the next run never dispatches.
    cap = client.put("/settings/spend", json={"daily_spend_cap_usd": "0.01"})
    assert cap.status_code == 200
    blocked = run(client, aid)
    assert blocked["status"] == "failed" and blocked["error_code"] == "spend_cap"
    assert len(seen.keys) == calls  # the provider was never called
    assert not any(s["kind"] == "llm" for s in blocked.get("spans", []))


# ---------------------------------------------------------------- evals across providers


class Lenient(FakeModelClient):
    """A second "provider" that ignores the prompt's category list: it never says security."""

    async def generate(self, **kw) -> ModelTurn:
        turn = await super().generate(**kw)
        if turn.text:
            turn = replace(turn, text=turn.text.replace('"security"', '"other"'))
        return turn


def test_gate_catches_a_provider_switch_that_regresses(client, caller, keys):
    seen = Seen()
    use_provider(client, keys, Lenient(), seen)
    res = client.post("/agents/sample")
    aid = res.json()["id"]
    body = {"system_prompt": SYSTEM_PROMPT, "model": "openai:gpt-test", "tools": TOOLS}
    candidate = client.post(f"/agents/{aid}/versions", json=body)
    assert candidate.status_code == 201, candidate.text

    # The creator's personal key pays for the eval's trials.
    put_key(client, "openai", KEY_A, "personal")
    ev = eval_of(client, aid, candidate.json()["id"])
    assert ev["status"] == "done" and ev["verdict"] == "fail", ev
    assert any(r.startswith("Regressed:") for r in ev["reasons"])
    assert set(seen.keys) == {KEY_A}
    scopes = sql(
        client,
        "SELECT DISTINCT provider, key_scope FROM runs WHERE eval_id = %s ORDER BY provider",
        ev["id"],
    )
    assert scopes == [
        {"provider": "fake", "key_scope": None},
        {"provider": "openai", "key_scope": "personal"},
    ]
    calls = len(seen.keys)
    # Rotating the key keeps cached trials: the cache key has no key or scope in it.
    put_key(client, "openai", KEY_W, "personal")
    again = eval_of(client, aid, candidate.json()["id"])
    assert again["verdict"] == "fail" and len(seen.keys) == calls
    assert len(SAMPLE_CASES) == ev["case_count"]


def test_eval_without_a_key_is_interrupted_not_failed(client, keys, no_preflight):
    seen = Seen()
    use_provider(client, keys, Lenient(), seen)
    aid = client.post("/agents/sample").json()["id"]
    body = {"system_prompt": SYSTEM_PROMPT, "model": "openai:gpt-test", "tools": TOOLS}
    vid = client.post(f"/agents/{aid}/versions", json=body).json()["id"]
    ev = eval_of(client, aid, vid)
    assert ev["status"] == "error" and ev["verdict"] is None
    assert "model_key_missing" in ev["error_message"]


def test_model_error_codes_are_terminal(client, keys):
    put_key(client, "openai", KEY_W, "workspace")
    seen = Seen()
    use_provider(client, keys, Model(ModelAuthError("rejected")), seen)
    result = run(client, agent(client))
    assert result["error_code"] == "model_auth_failed" and len(seen.keys) == 1


def test_real_openai_adapter_runs_a_byok_turn(client, keys, httpserver, monkeypatch):
    monkeypatch.setattr(get_settings(), "model_base_url_allow_private", True)
    httpserver.expect_request("/v1/chat/completions").respond_with_data(
        openai_stream(chunk({"content": VALID}), chunk({}, "stop"), chunk(usage=USAGE)),
        content_type="text/event-stream",
    )
    put_key(client, "openai", KEY_W, "personal", base_url=httpserver.url_for("/v1"))
    client.app.state.models = worker.build_models(get_settings(), keys)
    result = run(client, agent(client, "openai:llama-3.1-8b"))
    assert result["status"] == "succeeded", result
    assert result["input_tokens"] == 50 and result["key_scope"] == "personal"
    sent = httpserver.log[0][0]
    assert sent.headers["Authorization"] == f"Bearer {KEY_W}"
