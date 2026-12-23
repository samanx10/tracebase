"""Authoring (plan W6): agents from templates, output contracts, generic input, trying
a version, idempotent creation, the model-key preflight, archive and release policy."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import templates
from app.runtime import agent as runtime_agent
from app.runtime.fake_model import FakeModelClient, extract_invoice
from app.sample_agent import SAMPLE_TICKET, SYSTEM_PROMPT, TOOLS
from tests.conftest import drain
from tests.test_durability import sql
from tests.test_release_api import BETTER_PROMPT, eval_of, new_version, setup
from tests.test_runs_api import use_model

# The generic runtime (W7: runtime/output.py wired into the loop, `seed_message`) runs
# free-text and JSON agents. Until that branch is merged here, those runs can't succeed.
GENERIC_RUNTIME = hasattr(runtime_agent, "seed_message")


def create(client, **body) -> dict:
    res = client.post("/agents", json=body)
    assert res.status_code == 201, res.text
    return res.json()


def start(client, agent_id: str, body: dict, key: str | None = None):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(f"/agents/{agent_id}/runs", json=body, headers=headers)


# ---------------------------------------------------------------- templates and slugs


def test_templates_are_listed_with_what_the_form_needs(client):
    res = client.get("/agents/templates")
    assert res.status_code == 200
    listed = {t["slug"]: t for t in res.json()["templates"]}
    assert set(listed) == {
        "it-triage",
        "it-triage-conduit",
        "docs-qa-conduit",
        "json-extractor",
        "blank",
    }
    extractor = listed["json-extractor"]
    assert extractor["output_schema"]["preset"] == "json"
    assert extractor["starter_case_count"] == 2 and extractor["sample_input"]
    assert listed["docs-qa-conduit"]["needs_conduit"] is True
    assert listed["it-triage"]["output_schema"] is None


def test_create_from_template_fills_the_version_sample_and_cases(client):
    agent = create(client, name="Invoice extractor", template="json-extractor")
    assert agent["slug"] == "invoice-extractor"
    assert agent["template"] == "json-extractor"
    assert agent["output_preset"] == "json"
    assert agent["model"] == "fake:extract" and agent["tools"] == []
    assert agent["sample_input"] == templates.INVOICE_SAMPLE
    assert agent["case_count"] == 2
    cases = client.get(f"/agents/{agent['id']}/cases").json()["cases"]
    assert {c["source"] for c in cases} == {"seed"}
    assert cases[0]["input"] == {"input": templates.INVOICE_SAMPLE}
    detail = client.get(f"/agents/{agent['id']}").json()
    assert detail["versions"][0]["output_schema"]["schema"] == templates.INVOICE_SCHEMA


def test_body_fields_override_the_template_and_cases_are_optional(client):
    agent = create(
        client,
        name="Plain",
        template="blank",
        system_prompt="Answer in French.",
        sample_input={"question": "Bonjour?"},
        starter_cases=False,
    )
    detail = client.get(f"/agents/{agent['id']}").json()
    assert detail["versions"][0]["system_prompt"] == "Answer in French."
    assert detail["output_preset"] == "text"
    assert detail["sample_input"] == {"question": "Bonjour?"}
    assert detail["case_count"] == 0


def test_slugs_get_a_numeric_suffix_and_explicit_ones_conflict(client):
    first = create(client, name="Invoice extractor", template="json-extractor")
    second = create(client, name="Invoice  Extractor!", template="json-extractor")
    third = create(client, name="invoice extractor", template="json-extractor")
    assert [first["slug"], second["slug"], third["slug"]] == [
        "invoice-extractor",
        "invoice-extractor-2",
        "invoice-extractor-3",
    ]
    res = client.post(
        "/agents", json={"name": "X", "slug": "invoice-extractor", "template": "blank"}
    )
    assert res.status_code == 409 and res.json()["code"] == "slug_taken"
    assert create(client, name="!!!", template="blank")["slug"] == "agent"


def test_create_refuses_unknown_templates_and_missing_fields(client):
    res = client.post("/agents", json={"name": "X", "template": "nope"})
    assert res.status_code == 422 and res.json()["code"] == "unknown_template"
    res = client.post("/agents", json={"name": "X"})
    assert res.status_code == 422 and res.json()["code"] == "missing_fields"
    res = client.post("/agents", json={"name": "X", "template": "blank", "tools": ["rm_rf"]})
    assert res.status_code == 422


def test_sample_agents_carry_their_sample_input_and_examples(client):
    agent = setup(client)
    assert agent["sample_input"] == SAMPLE_TICKET
    assert agent["examples"][0] == {"label": "VPN", "input": SAMPLE_TICKET}
    # An agent made without a template still gets triage examples by its contract.
    plain = create(client, name="T", system_prompt="Triage.", model="fake:triage")
    assert plain["examples"] and plain["sample_input"] == SAMPLE_TICKET
    text = create(client, name="F", template="blank")
    assert text["examples"] == [] and text["sample_input"] is None


# ---------------------------------------------------------------- output contracts and hashes


def legacy_hash(prompt: str, model: str, tools: list[str], steps: int) -> str:
    canonical = json.dumps([prompt, model, tools, steps], separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def test_versions_without_a_contract_keep_the_original_hash(client):
    agent = setup(client)
    v1 = client.get(f"/agents/{agent['id']}").json()["versions"][0]
    assert v1["output_schema"] is None
    assert v1["content_hash"] == legacy_hash(SYSTEM_PROMPT, "fake:triage", TOOLS, 6)
    body = {"system_prompt": BETTER_PROMPT, "model": "fake:triage", "tools": TOOLS}
    explicit = {**body, "output_schema": {"preset": "triage"}}
    v2 = client.post(f"/agents/{agent['id']}/versions", json=explicit).json()
    assert v2["content_hash"] == legacy_hash(BETTER_PROMPT, "fake:triage", TOOLS, 6)
    assert v2["output_schema"] is None
    # Explicit triage and no contract are the same version.
    res = client.post(f"/agents/{agent['id']}/versions", json=body)
    assert res.status_code == 409 and res.json()["code"] == "identical_version"


def test_a_contract_is_part_of_the_hash_and_schemas_are_checked(client):
    agent = setup(client)
    body = {"system_prompt": SYSTEM_PROMPT, "model": "fake:triage", "tools": TOOLS}
    text = client.post(
        f"/agents/{agent['id']}/versions", json={**body, "output_schema": {"preset": "text"}}
    )
    assert text.status_code == 201, text.text
    assert text.json()["content_hash"] != legacy_hash(SYSTEM_PROMPT, "fake:triage", TOOLS, 6)
    schema = {"type": "object", "required": ["a"]}
    with_schema = client.post(
        f"/agents/{agent['id']}/versions",
        json={**body, "output_schema": {"preset": "json", "schema": schema}},
    )
    assert with_schema.status_code == 201
    assert with_schema.json()["output_schema"] == {"preset": "json", "schema": schema}
    for bad in (
        {"preset": "json", "schema": {"type": "nonsense"}},
        {"preset": "text", "schema": {"type": "object"}},
        {"preset": "xml"},
    ):
        res = client.post(f"/agents/{agent['id']}/versions", json={**body, "output_schema": bad})
        assert res.status_code == 422, bad


def test_new_versions_record_their_base(client):
    agent = setup(client)
    live = agent["live_version_id"]
    body = {"system_prompt": BETTER_PROMPT, "model": "fake:triage", "tools": TOOLS}
    res = client.post(f"/agents/{agent['id']}/versions", json={**body, "base_version_id": live})
    assert res.status_code == 201
    versions = client.get(f"/agents/{agent['id']}").json()["versions"]
    assert versions[0]["base_version"] == 1
    other = create(client, name="Other", template="blank")
    res = client.post(
        f"/agents/{agent['id']}/versions",
        json={**body, "system_prompt": "x", "base_version_id": other["live_version_id"]},
    )
    assert res.status_code == 404


# ---------------------------------------------------------------- input


def test_input_and_its_ticket_alias(client):
    use_model(client, FakeModelClient())
    triage = setup(client)
    text = create(client, name="Free", template="blank")
    res = start(client, triage["id"], {"input": "VPN down"})
    assert res.status_code == 202
    assert sql(client, "SELECT input FROM runs WHERE id = %s", res.json()["id"]) == [
        {"input": {"ticket": "VPN down"}}
    ]
    res = start(client, text["id"], {"input": "What is 2+2?"})
    assert sql(client, "SELECT input FROM runs WHERE id = %s", res.json()["id"]) == [
        {"input": {"input": "What is 2+2?"}}
    ]
    res = start(client, text["id"], {"input": {"question": "hi", "lang": "en"}})
    assert res.status_code == 202
    for bad in (
        {},
        {"input": "a", "ticket": "b"},
        {"input": " "},
        {"input": {}},
        {"ticket": "x" * 4001},
    ):
        assert start(client, text["id"], bad).status_code == 422, bad
    assert start(client, text["id"], {"input": "x" * 20_000}).status_code == 202


def test_ticket_runs_still_succeed_end_to_end(client):
    use_model(client, FakeModelClient())
    agent = setup(client)
    res = start(client, agent["id"], {"input": SAMPLE_TICKET})
    drain(client)
    run = client.get(f"/runs/{res.json()['id']}").json()
    assert run["status"] == "succeeded" and run["output"]["category"] == "network"
    assert run["playground"] is False and run["is_live_version"] is True


@pytest.mark.skipif(not GENERIC_RUNTIME, reason="needs W7's generic output runtime")
def test_json_extractor_runs_its_sample_to_valid_json(client):
    use_model(client, FakeModelClient())
    agent = create(client, name="Invoice extractor", template="json-extractor")
    res = start(client, agent["id"], {"input": agent["sample_input"]})
    drain(client)
    run = client.get(f"/runs/{res.json()['id']}").json()
    assert run["status"] == "succeeded", run
    assert run["output"] == extract_invoice(templates.INVOICE_SAMPLE)


def test_the_offline_extractor_reads_invoices():
    assert extract_invoice(templates.INVOICE_SAMPLE) == {
        "invoice_number": "INV-5512",
        "vendor": "Northwind Supplies",
        "total": 1240.0,
        "currency": "USD",
        "due_date": "2027-01-15",
    }


# ---------------------------------------------------------------- trying a version


def test_a_saved_version_runs_as_a_playground_run_outside_metrics(client):
    use_model(client, FakeModelClient())
    agent = setup(client)
    v2 = new_version(client, agent["id"], BETTER_PROMPT)
    res = start(client, agent["id"], {"input": SAMPLE_TICKET, "version_id": v2["id"]})
    assert res.status_code == 202 and res.json()["playground"] is True
    live = start(client, agent["id"], {"input": SAMPLE_TICKET})
    assert live.json()["playground"] is False
    drain(client)
    run = client.get(f"/runs/{res.json()['id']}").json()
    assert run["status"] == "succeeded" and run["version"] == 2
    assert run["playground"] is True and run["is_live_version"] is False
    metrics = client.get("/metrics").json()["versions"]
    assert [(m["version"], m["runs"]) for m in metrics] == [(1, 1)]
    assert client.get(f"/agents/{agent['id']}").json()["run_count"] == 1


def test_another_agents_version_is_404(client):
    agent = setup(client)
    other = create(client, name="Other", template="blank")
    res = start(client, agent["id"], {"input": "x", "version_id": other["live_version_id"]})
    assert res.status_code == 404


# ---------------------------------------------------------------- idempotency


def test_the_same_key_names_one_run(client):
    agent = setup(client)
    first = start(client, agent["id"], {"input": "VPN down"}, key="key-1")
    again = start(client, agent["id"], {"input": "VPN down"}, key="key-1")
    assert first.status_code == again.status_code == 202
    assert again.json()["id"] == first.json()["id"] and again.json()["replayed"] is True
    other = start(client, agent["id"], {"input": "Something else"}, key="key-1")
    assert other.status_code == 409 and other.json()["code"] == "idempotency_key_reused"
    assert start(client, agent["id"], {"input": "VPN down"}, key="bad key").status_code == 422
    rows = sql(client, "SELECT count(*) AS n FROM runs WHERE agent_id = %s", agent["id"])
    assert rows == [{"n": 1}]


def test_concurrent_requests_with_one_key_make_one_run(client):
    agent = setup(client)
    with ThreadPoolExecutor(6) as pool:
        results = list(
            pool.map(
                lambda _: start(client, agent["id"], {"input": "VPN down"}, key="double-click"),
                range(6),
            )
        )
    assert {r.status_code for r in results} == {202}
    assert len({r.json()["id"] for r in results}) == 1
    runs = sql(client, "SELECT id FROM runs WHERE agent_id = %s", agent["id"])
    assert len(runs) == 1
    assert sql(client, "SELECT count(*) AS n FROM jobs WHERE run_id = %s", runs[0]["id"]) == [
        {"n": 1}
    ]


def test_eval_keys_name_one_eval(client):
    use_model(client, FakeModelClient())
    agent = setup(client)
    v2 = new_version(client, agent["id"], BETTER_PROMPT)
    body = {"candidate_version_id": v2["id"]}
    headers = {"Idempotency-Key": "ci-run-42"}
    first = client.post(f"/agents/{agent['id']}/evals", json=body, headers=headers)
    again = client.post(f"/agents/{agent['id']}/evals", json=body, headers=headers)
    assert first.status_code == again.status_code == 202
    assert first.json()["id"] == again.json()["id"]
    rows = sql(client, "SELECT count(*) AS n FROM eval_runs WHERE agent_id = %s", agent["id"])
    assert rows == [{"n": 1}]


# ---------------------------------------------------------------- preflight


def test_runs_and_evals_without_a_usable_key_are_refused_up_front(client):
    agent = create(client, name="BYOK", system_prompt="Triage.", model="openai:gpt-test")
    res = start(client, agent["id"], {"input": "x"})
    assert res.status_code == 409 and res.json()["code"] == "model_key_missing"
    assert "OpenAI" in res.json()["detail"]
    assert sql(client, "SELECT count(*) AS n FROM runs WHERE agent_id = %s", agent["id"]) == [
        {"n": 0}
    ]
    triage = setup(client)
    body = {"system_prompt": SYSTEM_PROMPT, "model": "openai:gpt-test", "tools": TOOLS}
    vid = client.post(f"/agents/{triage['id']}/versions", json=body).json()["id"]
    res = client.post(f"/agents/{triage['id']}/evals", json={"candidate_version_id": vid})
    assert res.status_code == 409 and res.json()["code"] == "model_key_missing"


# ---------------------------------------------------------------- manage


def test_rename_archive_and_restore(client):
    agent = setup(client)
    path = f"/agents/{agent['id']}"
    assert client.patch(path, json={"name": "Help desk"}).json()["name"] == "Help desk"
    assert client.patch(path, json={"name": None}).status_code == 422
    archived = client.patch(path, json={"archived": True}).json()
    assert archived["archived_at"] is not None
    listed = client.get("/agents").json()
    assert listed["agents"] == [] and listed["archived_count"] == 1
    assert [a["id"] for a in client.get("/agents?archived=only").json()["agents"]] == [agent["id"]]
    assert len(client.get("/agents?archived=include").json()["agents"]) == 1
    res = start(client, agent["id"], {"input": "x"})
    assert res.status_code == 409 and res.json()["code"] == "agent_archived"
    body = {"system_prompt": BETTER_PROMPT, "model": "fake:triage", "tools": TOOLS}
    assert client.post(f"{path}/versions", json=body).status_code == 409
    # Still readable, with its history.
    assert client.get(path).status_code == 200
    assert client.patch(path, json={"archived": False}).json()["archived_at"] is None
    assert start(client, agent["id"], {"input": "x"}).status_code == 202


def test_archived_agents_leave_metrics(client):
    use_model(client, FakeModelClient())
    agent = setup(client)
    start(client, agent["id"], {"input": SAMPLE_TICKET})
    drain(client)
    assert client.get("/metrics").json()["versions"]
    client.patch(f"/agents/{agent['id']}", json={"archived": True})
    assert client.get("/metrics").json()["versions"] == []


def test_sample_input_can_be_changed_and_cleared(client):
    agent = create(client, name="Free", template="blank")
    path = f"/agents/{agent['id']}"
    assert client.patch(path, json={"sample_input": "Hello"}).json()["sample_input"] == "Hello"
    assert client.patch(path, json={"sample_input": None}).json()["sample_input"] is None
    assert client.patch(path, json={"sample_input": ""}).status_code == 422


# ---------------------------------------------------------------- release policy


def test_release_policy_sets_trials_and_stales_gates_when_it_changes(client):
    use_model(client, FakeModelClient())
    agent = setup(client)
    path = f"/agents/{agent['id']}"
    res = client.patch(path, json={"release_policy": {"trials": 1, "tolerance": 0.1}})
    assert res.status_code == 200 and res.json()["release_policy"] == {
        "trials": 1,
        "tolerance": 0.1,
    }
    v2 = new_version(client, agent["id"], BETTER_PROMPT)
    ev = eval_of(client, agent["id"], v2["id"])
    assert ev["trials"] == 1 and ev["tolerance"] == pytest.approx(0.1)
    assert ev["agent_name"] == agent["name"]
    assert ev["verdict"] == "pass" and ev["promotable"] is True
    assert ev["spend"]["runs"] == 2 * 3  # one trial per side per case
    client.patch(path, json={"release_policy": {"trials": 3}})
    stale = client.get(f"/evals/{ev['id']}").json()
    assert stale["promotable"] is False and stale["policy_matches"] is False
    res = client.post(f"{path}/promote", json={"eval_id": ev["id"]})
    assert res.status_code == 409
    for bad in ({"trials": 2}, {"tolerance": 0.9}):
        assert client.patch(path, json={"release_policy": bad}).status_code == 422


def test_only_people_who_may_promote_change_the_policy(client, caller):
    agent = setup(client)
    project = caller.principal.workspace
    caller.act_as(project=project, role="member", sub="user_member")
    res = client.patch(f"/agents/{agent['id']}", json={"release_policy": {"trials": 1}})
    assert res.status_code == 403 and res.json()["code"] == "promote_not_allowed"
    # Members can still rename.
    assert client.patch(f"/agents/{agent['id']}", json={"name": "Renamed"}).status_code == 200


def test_eval_and_promotion_lists_page_by_cursor(client):
    use_model(client, FakeModelClient())
    agent = setup(client)
    for prompt in (BETTER_PROMPT, BETTER_PROMPT + " Two.", BETTER_PROMPT + " Three."):
        v = new_version(client, agent["id"], prompt)
        eval_of(client, agent["id"], v["id"])
    page = client.get(f"/agents/{agent['id']}/evals?limit=2").json()
    assert len(page["evals"]) == 2 and page["next_cursor"]
    rest = client.get(
        f"/agents/{agent['id']}/evals", params={"limit": 2, "before": page["next_cursor"]}
    ).json()
    assert len(rest["evals"]) == 1 and rest["next_cursor"] is None
    ids = [e["id"] for e in page["evals"] + rest["evals"]]
    assert len(set(ids)) == 3
    assert client.get(f"/agents/{agent['id']}/evals?before=junk").status_code == 422
    promotions = client.get(f"/agents/{agent['id']}/promotions").json()
    assert promotions == {"promotions": [], "next_cursor": None}
