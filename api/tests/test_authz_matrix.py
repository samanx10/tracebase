"""Every API route, listed once, with who may call it. Built from the app's own routes:

- a route missing from MATRIX (or listed but gone) fails the first test, so a new
  route has to say here who may call it and what an API token needs;
- project B, as its owner, calling any route with project A's ids gets 404, and lists
  never show A's ids;
- nothing B sends changes any of A's rows;
- a member of A gets 403 on the admin-only routes.
"""

import secrets
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute

from app import token_auth
from tests.conftest import drain
from tests.test_api_tokens import create as create_token
from tests.test_durability import sql
from tests.test_release_api import BETTER_PROMPT, eval_of, new_version, setup, version_body
from tests.test_runs_api import run

PUBLIC = "public"  # no credentials at all
ANY = "any"  # any verified principal, demo sessions included
ADMIN = "admin"  # admins and the owner only (403 for members)
UNSET = object()


@dataclass(frozen=True)
class Rule:
    who: str
    # The token scope token_auth.required_scope must give this route (None: tokens refused).
    token: str | None
    # A request body that passes validation, so B reaches the ownership check.
    body: Any = UNSET
    # Path parameters naming A's objects: B must get 404.
    owned: tuple[str, ...] = field(default_factory=tuple)


AGENT = ("agent_id",)
MATRIX: dict[tuple[str, str], Rule] = {
    ("GET", "/healthz"): Rule(PUBLIC, "read"),
    ("GET", "/readyz"): Rule(PUBLIC, "read"),
    ("GET", "/me"): Rule(ANY, "read"),
    # agents and runs
    ("GET", "/agents"): Rule(ANY, "read"),
    ("POST", "/agents"): Rule(
        ANY,
        "admin",
        {**version_body("Triage."), "name": "B's agent", "slug": "bs-agent"},
    ),
    ("POST", "/agents/sample"): Rule(ANY, "admin"),
    ("POST", "/agents/sample/conduit"): Rule(ANY, "admin"),
    ("GET", "/agents/templates"): Rule(ANY, "read"),
    ("GET", "/agents/{agent_id}"): Rule(ANY, "read", owned=AGENT),
    ("PATCH", "/agents/{agent_id}"): Rule(ANY, "admin", {"name": "B was here"}, AGENT),
    ("POST", "/agents/{agent_id}/runs"): Rule(ANY, "runs:write", {"ticket": "x"}, AGENT),
    ("GET", "/runs"): Rule(ANY, "read"),
    ("GET", "/runs/{run_id}"): Rule(ANY, "read", owned=("run_id",)),
    ("GET", "/runs/{run_id}/events"): Rule(ANY, "read", owned=("run_id",)),
    ("GET", "/approvals"): Rule(ANY, "read"),
    # run and eval control (W7)
    ("POST", "/runs/{run_id}/cancel"): Rule(ANY, "runs:write", owned=("run_id",)),
    ("POST", "/runs/{run_id}/rerun"): Rule(ANY, "runs:write", {"version": "same"}, ("run_id",)),
    ("POST", "/evals/{eval_id}/cancel"): Rule(ANY, "evals:write", owned=("eval_id",)),
    ("POST", "/evals/{eval_id}/resume"): Rule(ANY, "evals:write", owned=("eval_id",)),
    ("POST", "/runs/{run_id}/approvals/{approval_id}"): Rule(
        ANY, None, {"decision": "approved"}, ("run_id", "approval_id")
    ),
    # release loop
    ("POST", "/agents/{agent_id}/versions"): Rule(
        ANY, "evals:write", version_body("B was here."), AGENT
    ),
    ("GET", "/agents/{agent_id}/cases"): Rule(ANY, "read", owned=AGENT),
    ("POST", "/agents/{agent_id}/cases"): Rule(
        ANY, "evals:write", {"run_id": "{run_id}", "expected_category": "access"}, AGENT
    ),
    ("PATCH", "/agents/{agent_id}/cases/{case_id}"): Rule(
        ANY, "evals:write", {"name": "B was here"}, ("agent_id", "case_id")
    ),
    ("POST", "/agents/{agent_id}/cases/import"): Rule(
        ANY, "evals:write", {"format": "lines", "content": "B was here"}, AGENT
    ),
    ("GET", "/agents/{agent_id}/cases/export.jsonl"): Rule(ANY, "read", owned=AGENT),
    ("DELETE", "/agents/{agent_id}/cases/{case_id}"): Rule(
        ANY, "evals:write", owned=("agent_id", "case_id")
    ),
    ("POST", "/agents/{agent_id}/evals"): Rule(
        ANY, "evals:write", {"candidate_version_id": "{version_id}"}, AGENT
    ),
    ("GET", "/agents/{agent_id}/evals"): Rule(ANY, "read", owned=AGENT),
    ("GET", "/evals/{eval_id}"): Rule(ANY, "read", owned=("eval_id",)),
    ("GET", "/evals/{eval_id}/events"): Rule(ANY, "read", owned=("eval_id",)),
    ("POST", "/agents/{agent_id}/promote"): Rule(
        ANY, "evals:write", {"eval_id": "{eval_id}"}, AGENT
    ),
    ("POST", "/agents/{agent_id}/rollback"): Rule(ANY, "evals:write", owned=AGENT),
    ("GET", "/agents/{agent_id}/promotions"): Rule(ANY, "read", owned=AGENT),
    ("GET", "/metrics"): Rule(ANY, "read"),
    # settings
    ("GET", "/settings/model-keys"): Rule(ANY, "read"),
    ("PUT", "/settings/model-keys/{provider}"): Rule(
        ANY, "admin", {"key": "sk-bbbbbbbbbbbbbbbb", "scope": "personal"}
    ),
    ("DELETE", "/settings/model-keys/{provider}"): Rule(ANY, "admin"),
    ("POST", "/settings/model-keys/{provider}/verify"): Rule(ANY, "admin"),
    ("GET", "/models/providers"): Rule(ANY, "read"),
    ("GET", "/settings/spend"): Rule(ANY, "read"),
    ("PUT", "/settings/spend"): Rule(ADMIN, "admin", {"daily_spend_cap_usd": 1}),
    ("GET", "/settings/release-access"): Rule(ANY, "read"),
    ("PUT", "/settings/release-access"): Rule(ADMIN, "admin", {"members_may_promote": True}),
    ("GET", "/settings/conduit"): Rule(ANY, "read"),
    ("PUT", "/settings/conduit"): Rule(
        ADMIN,
        "admin",
        {"url": "https://conduit.example.com", "client_id": "agt", "client_secret": "s" * 12},
    ),
    ("DELETE", "/settings/conduit"): Rule(ADMIN, "admin"),
    ("POST", "/settings/conduit/test"): Rule(ADMIN, "admin"),
    ("GET", "/settings/conduit/sample-check"): Rule(ANY, "read"),
    # Conduit per agent and per run (W9)
    ("GET", "/agents/{agent_id}/conduit"): Rule(ANY, "read", owned=AGENT),
    ("PUT", "/agents/{agent_id}/conduit"): Rule(
        ADMIN,
        "admin",
        {"url": "https://conduit.example.com", "client_id": "agt", "client_secret": "s" * 12},
        AGENT,
    ),
    ("DELETE", "/agents/{agent_id}/conduit"): Rule(ADMIN, "admin", owned=AGENT),
    ("POST", "/agents/{agent_id}/conduit/test"): Rule(ADMIN, "admin", owned=AGENT),
    ("GET", "/agents/{agent_id}/conduit/drift"): Rule(ANY, "read", owned=AGENT),
    ("POST", "/agents/{agent_id}/conduit/refresh-specs"): Rule(ANY, "admin", owned=AGENT),
    ("POST", "/runs/{run_id}/conduit/refresh"): Rule(
        ANY, "runs:write", {"poll": True}, ("run_id",)
    ),
    ("GET", "/tools"): Rule(ANY, "read"),
    # webhooks and runtime settings (W7)
    ("GET", "/settings/webhooks"): Rule(ADMIN, "read"),
    ("POST", "/settings/webhooks"): Rule(
        ADMIN, "admin", {"url": "https://hooks.example.com/b", "events": ["run.failed"]}
    ),
    ("PUT", "/settings/webhooks/{endpoint_id}"): Rule(
        ADMIN,
        "admin",
        {"url": "https://hooks.example.com/b", "events": ["run.failed"]},
        ("endpoint_id",),
    ),
    ("DELETE", "/settings/webhooks/{endpoint_id}"): Rule(ADMIN, "admin", owned=("endpoint_id",)),
    ("POST", "/settings/webhooks/{endpoint_id}/rotate"): Rule(
        ADMIN, "admin", owned=("endpoint_id",)
    ),
    ("POST", "/settings/webhooks/{endpoint_id}/test"): Rule(ADMIN, "admin", owned=("endpoint_id",)),
    ("GET", "/settings/webhooks/{endpoint_id}/deliveries"): Rule(
        ADMIN, "read", owned=("endpoint_id",)
    ),
    ("GET", "/settings/runtime"): Rule(ANY, "read"),
    ("PUT", "/settings/runtime"): Rule(ADMIN, "admin", {"eval_concurrency": 2}),
    ("GET", "/settings/events"): Rule(ADMIN, "read"),
    ("GET", "/settings/api-tokens"): Rule(ADMIN, None),
    ("POST", "/settings/api-tokens"): Rule(ADMIN, None, {"name": "B", "scopes": ["read"]}),
    ("DELETE", "/settings/api-tokens/{token_id}"): Rule(ADMIN, None, owned=("token_id",)),
}

# FastAPI's own pages, not product routes.
FRAMEWORK = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}


def api_routes(app: FastAPI) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()

    def walk(routes: list[Any]) -> None:
        for route in routes:
            if isinstance(route, APIRoute):
                if route.path not in FRAMEWORK:
                    found.update((m, route.path) for m in route.methods or () if m != "HEAD")
            elif hasattr(route, "original_router"):
                walk(route.original_router.routes)
            elif hasattr(route, "routes"):
                walk(route.routes)

    walk(list(app.router.routes))
    return found


def test_every_route_is_in_the_matrix(client):
    assert isinstance(client.app, FastAPI)
    routes = api_routes(client.app)
    missing = sorted(routes - MATRIX.keys())
    stale = sorted(MATRIX.keys() - routes)
    assert not missing, f"Add these routes to MATRIX (who may call them, token scope): {missing}"
    assert not stale, f"These MATRIX rows have no route any more: {stale}"


@pytest.mark.parametrize(("method", "path"), sorted(MATRIX))
def test_token_scopes_match_the_matrix(method, path):
    assert token_auth.required_scope(method, path) == MATRIX[(method, path)].token


# ---------------------------------------------------------------- project A, seen from B


@pytest.fixture
def project_a(client, caller) -> dict[str, str]:
    """A project with one of everything, owned by the default caller."""
    agent = setup(client)
    first = run(client, agent["id"])
    version = new_version(client, agent["id"], BETTER_PROMPT)
    ev = eval_of(client, agent["id"], version["id"])
    cases = client.get(f"/agents/{agent['id']}/cases").json()["cases"]
    token = create_token(client, "read")
    assert client.put("/settings/spend", json={"daily_spend_cap_usd": 7}).status_code == 200
    project = caller.principal.workspace or ""
    # A webhook endpoint, written directly: this server has no secrets key for sealing.
    endpoint = "whk_" + secrets.token_hex(6)
    sql(
        client,
        "INSERT INTO webhook_endpoints (id, project_id, url, events, sealed_secret, secret_last4,"
        " created_by, updated_by) VALUES (%s, %s, 'https://hooks.example.com/a',"
        " ARRAY['run.failed'], %s, 'abcd', 'user_a', 'user_a')",
        endpoint,
        project,
        b"x" * 40,
    )
    drain(client)
    return {
        "project": project,
        "agent_id": agent["id"],
        "run_id": first["id"],
        "version_id": version["id"],
        "eval_id": ev["id"],
        "case_id": cases[0]["id"],
        "token_id": token["id"],
        "endpoint_id": endpoint,
        # Never issued, but well-formed: the run check must fail first.
        "approval_id": "apr_000000000000",
        "provider": "openai",
    }


def snapshot(client, ids: dict[str, str]) -> dict[str, list[Any]]:
    """Every row of A's, from every table that can be traced to A."""
    tables = sql(
        client,
        "SELECT table_name, array_agg(column_name::text) AS cols FROM information_schema.columns"
        " WHERE table_schema = 'public' GROUP BY table_name ORDER BY table_name",
    )
    agents = [
        r["id"] for r in sql(client, "SELECT id FROM agents WHERE project_id = %s", ids["project"])
    ]
    runs = [
        r["id"] for r in sql(client, "SELECT id FROM runs WHERE project_id = %s", ids["project"])
    ]
    evals = [
        r["id"]
        for r in sql(client, "SELECT id FROM eval_runs WHERE project_id = %s", ids["project"])
    ]
    out: dict[str, list[Any]] = {}
    for table in tables:
        name, cols = table["table_name"], set(table["cols"])
        for column, values in (
            ("project_id", ids["project"]),
            ("agent_id", agents),
            ("run_id", runs),
            ("eval_id", evals),
        ):
            if column in cols:
                op = "= %s" if isinstance(values, str) else "= ANY(%s)"
                rows = sql(client, f'SELECT * FROM "{name}" WHERE {column} {op}', values)
                out[name] = sorted(repr(sorted(r.items())) for r in rows)
                break
    return out


def concrete(path: str, ids: dict[str, str]) -> str:
    for key, value in ids.items():
        path = path.replace("{" + key + "}", value)
    return path


def body_for(rule: Rule, ids: dict[str, str]) -> Any:
    if rule.body is UNSET:
        return None
    if isinstance(rule.body, dict):
        return {k: concrete(v, ids) if isinstance(v, str) else v for k, v in rule.body.items()}
    return rule.body


def test_another_project_gets_404_and_changes_nothing(client, caller, project_a):
    before = snapshot(client, project_a)
    # The snapshot really covers A: its agent, runs, evals, versions, token and audit.
    for table in ("agents", "agent_versions", "runs", "eval_runs", "api_tokens", "settings_events"):
        assert before.get(table), table
    secrets = [project_a[k] for k in ("agent_id", "run_id", "version_id", "eval_id", "case_id")]
    caller.act_as(project="prj_matrix_b", role="owner", sub="user_b_owner")
    problems: list[str] = []
    for (method, path), rule in sorted(MATRIX.items()):
        if rule.who == PUBLIC:
            continue
        url = concrete(path, project_a)
        res = client.request(method, url, json=body_for(rule, project_a))
        if rule.owned:
            if res.status_code != 404:
                problems.append(f"{method} {path}: {res.status_code} (want 404)")
        elif any(secret in res.text for secret in secrets):
            problems.append(f"{method} {path}: response mentions project A's ids")
    assert not problems, problems
    drain(client)
    caller.act_as(project=project_a["project"], role="owner")
    assert snapshot(client, project_a) == before


def test_members_get_403_on_admin_routes(client, caller, project_a):
    caller.act_as(project=project_a["project"], role="member", sub="user_a_member")
    before = snapshot(client, project_a)
    for (method, path), rule in sorted(MATRIX.items()):
        if rule.who != ADMIN:
            continue
        res = client.request(method, concrete(path, project_a), json=body_for(rule, project_a))
        assert res.status_code == 403, (method, path, res.status_code, res.text)
    assert snapshot(client, project_a) == before


def test_public_routes_need_no_credentials(client):
    assert isinstance(client.app, FastAPI)
    for (method, path), rule in MATRIX.items():
        if rule.who == PUBLIC:
            assert client.request(method, path).status_code == 200
