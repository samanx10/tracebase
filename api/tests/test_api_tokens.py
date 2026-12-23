"""Project API tokens (tbk_...): created by admins, shown once, hashed at rest, scoped,
revocable, and bound to one project. Token requests go through the real
current_principal (no override), the way CI calls the API.
"""

import hashlib
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app import api_tokens, token_auth
from app.config import Settings
from app.server import create_app
from tests.conftest import drain
from tests.test_durability import sql
from tests.test_release_api import BETTER_PROMPT, setup, version_body


@pytest.fixture
def bare(api_db: str) -> Iterator[TestClient]:
    """The API with no auth override: only real credentials get in."""
    app = create_app(Settings(database_url=api_db, worker_enabled=False))
    with TestClient(app) as c:
        yield c


def create(client, *scopes: str, name: str = "CI", days: int | None = 90) -> dict:
    res = client.post(
        "/settings/api-tokens",
        json={"name": name, "scopes": list(scopes), "expires_in_days": days},
    )
    assert res.status_code == 201, res.text
    return res.json()


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------- format and policy


def test_generated_tokens_parse_and_only_the_secret_hash_is_kept():
    new = token_auth.generate()
    match = token_auth.TOKEN_PATTERN.match(new.token)
    assert match is not None and match.group(1) == new.id
    assert new.secret_sha256 == hashlib.sha256(match.group(2).encode()).digest()
    assert new.prefix == f"tbk_{new.id}_" and new.token.startswith(new.prefix)
    assert token_auth.generate().token != new.token


@pytest.mark.parametrize(
    ("method", "path", "scope"),
    [
        ("GET", "/agents", "read"),
        ("GET", "/evals/{eval_id}", "read"),
        ("GET", "/runs/{run_id}/events", "read"),
        ("POST", "/agents/{agent_id}/runs", "runs:write"),
        ("POST", "/runs/{run_id}/cancel", "runs:write"),
        ("POST", "/agents/{agent_id}/versions", "evals:write"),
        ("POST", "/agents/{agent_id}/cases/import", "evals:write"),
        ("POST", "/agents/{agent_id}/evals", "evals:write"),
        ("POST", "/evals/{eval_id}/cancel", "evals:write"),
        ("POST", "/agents/{agent_id}/promote", "evals:write"),
        ("POST", "/agents", "admin"),
        ("POST", "/agents/sample", "admin"),
        ("PUT", "/settings/spend", "admin"),
        ("GET", "/settings/api-tokens", None),
        ("POST", "/settings/api-tokens", None),
        ("DELETE", "/settings/api-tokens/{token_id}", None),
        ("POST", "/runs/{run_id}/approvals/{approval_id}", None),
        ("POST", "/something/new", None),
    ],
)
def test_route_policy(method, path, scope):
    assert token_auth.required_scope(method, path) == scope


def test_admin_implies_every_scope_and_every_scope_implies_read():
    assert token_auth.allows(frozenset({"admin"}), "runs:write")
    assert token_auth.allows(frozenset({"runs:write"}), "read")
    assert not token_auth.allows(frozenset({"read"}), "runs:write")
    assert not token_auth.allows(frozenset({"runs:write"}), "evals:write")


# ---------------------------------------------------------------- managing tokens


def test_create_shows_the_token_once_and_stores_only_a_hash(client, caller):
    made = create(client, "read", "evals:write", name="  GitHub   gate ")
    token = made["token"]
    assert token.startswith(made["prefix"]) and made["name"] == "GitHub gate"
    assert made["scopes"] == ["read", "evals:write"] and made["status"] == "active"
    listed = client.get("/settings/api-tokens").json()["tokens"]
    assert [t["id"] for t in listed] == [made["id"]]
    assert "token" not in listed[0] and "secret_sha256" not in listed[0]
    rows = sql(client, "SELECT secret_sha256, project_id FROM api_tokens WHERE id = %s", made["id"])
    assert token.encode() not in bytes(rows[0]["secret_sha256"])
    assert rows[0]["project_id"] == caller.principal.workspace


def test_only_admins_manage_tokens(client, caller):
    project = caller.principal.workspace
    made = create(client, "read")
    for role in ("member", "demo"):
        caller.act_as(project=project, role=role, sub=f"user_{role}")
        assert client.get("/settings/api-tokens").status_code == 403
        res = client.post("/settings/api-tokens", json={"name": "x", "scopes": ["read"]})
        assert res.status_code == 403
        assert client.delete(f"/settings/api-tokens/{made['id']}").status_code == 403
    caller.act_as(project=project, role="admin", sub="user_admin")
    assert client.get("/settings/api-tokens").status_code == 200


def test_bad_bodies_are_refused(client):
    for body in (
        {"name": "x", "scopes": []},
        {"name": "x", "scopes": ["write"]},
        {"name": "   ", "scopes": ["read"]},
        {"name": "x", "scopes": ["read"], "expires_in_days": 0},
        {"name": "x", "scopes": ["read"], "expires_in_days": 366},
    ):
        assert client.post("/settings/api-tokens", json=body).status_code == 422, body


def test_never_expiring_tokens_are_allowed(client):
    assert create(client, "read", days=None)["expires_at"] is None


def test_the_active_token_cap(client, monkeypatch):
    monkeypatch.setattr(api_tokens, "MAX_ACTIVE_TOKENS", 2)
    first = create(client, "read")
    create(client, "read")
    res = client.post("/settings/api-tokens", json={"name": "3", "scopes": ["read"]})
    assert res.status_code == 409 and res.json()["code"] == "token_limit"
    assert client.delete(f"/settings/api-tokens/{first['id']}").status_code == 204
    create(client, "read")


def test_create_and_revoke_are_audited(client, caller):
    made = create(client, "runs:write")
    assert client.delete(f"/settings/api-tokens/{made['id']}").status_code == 204
    # Revoking twice changes nothing and records nothing more.
    assert client.delete(f"/settings/api-tokens/{made['id']}").status_code == 204
    assert client.delete("/settings/api-tokens/0123456789abcdef").status_code == 404
    rows = sql(
        client,
        "SELECT action, target, detail FROM settings_events WHERE project_id = %s ORDER BY id",
        caller.principal.workspace,
    )
    assert [(r["action"], r["target"]) for r in rows] == [
        ("api_token.create", made["id"]),
        ("api_token.revoke", made["id"]),
    ]
    assert rows[0]["detail"]["scopes"] == ["runs:write"]
    assert all(made["token"] not in str(r["detail"]) for r in rows)


def test_tokens_are_listed_only_in_their_project(client, caller):
    create(client, "read")
    caller.act_as(project="prj_other_tokens", role="owner")
    assert client.get("/settings/api-tokens").json()["tokens"] == []


# ---------------------------------------------------------------- using tokens


def test_a_read_token_reads_its_project_and_stamps_last_used(client, bare):
    agent = setup(client)
    made = create(client, "read")
    token = made["token"]
    res = bare.get("/agents", headers=auth(token))
    assert res.status_code == 200 and [a["id"] for a in res.json()["agents"]] == [agent["id"]]
    assert bare.get(f"/agents/{agent['id']}", headers=auth(token)).status_code == 200
    me = bare.get("/me", headers=auth(token)).json()
    assert me["role"] == "service" and me["sub"].startswith("apitoken:")
    rows = sql(client, "SELECT last_used_at FROM api_tokens WHERE id = %s", made["id"])
    assert rows[0]["last_used_at"] is not None


def test_a_token_is_refused_outside_its_scopes(client, bare):
    agent = setup(client)
    token = create(client, "read")["token"]
    res = bare.post(f"/agents/{agent['id']}/runs", headers=auth(token), json={"ticket": "VPN down"})
    assert res.status_code == 403 and res.json()["code"] == "token_scope"
    assert "runs:write" in res.json()["detail"]
    res = bare.put("/settings/spend", headers=auth(token), json={"daily_spend_cap_usd": 5})
    assert res.status_code == 403 and res.json()["code"] == "token_scope"


def test_a_runs_token_starts_a_run_and_reads_its_trace(client, bare):
    agent = setup(client)
    token = create(client, "runs:write")["token"]
    res = bare.post(f"/agents/{agent['id']}/runs", headers=auth(token), json={"ticket": "VPN down"})
    assert res.status_code == 202, res.text
    drain(client)
    run = bare.get(f"/runs/{res.json()['id']}", headers=auth(token)).json()
    assert run["status"] == "succeeded"
    rows = sql(client, "SELECT created_by FROM runs WHERE id = %s", res.json()["id"])
    assert rows[0]["created_by"].startswith("apitoken:")


def test_an_evals_token_runs_the_ci_gate(client, bare):
    """The CI flow from docs/CI-GATE.md: new version, eval against live, poll the verdict."""
    agent = setup(client)
    token = create(client, "evals:write")["token"]
    res = bare.post(
        f"/agents/{agent['id']}/versions", headers=auth(token), json=version_body(BETTER_PROMPT)
    )
    assert res.status_code == 201, res.text
    started = bare.post(
        f"/agents/{agent['id']}/evals",
        headers=auth(token),
        json={"candidate_version_id": res.json()["id"]},
    )
    assert started.status_code == 202, started.text
    drain(client)
    ev = bare.get(f"/evals/{started.json()['id']}", headers=auth(token)).json()
    assert ev["status"] == "done" and ev["verdict"] == "pass", ev
    # Without admin, promotion follows Release access (members off by default).
    res = bare.post(
        f"/agents/{agent['id']}/promote", headers=auth(token), json={"eval_id": ev["id"]}
    )
    assert res.status_code == 403 and res.json()["code"] == "promote_not_allowed"
    assert "admin scope" in res.json()["detail"]
    # But a token can't start runs without runs:write.
    res = bare.post(f"/agents/{agent['id']}/runs", headers=auth(token), json={"ticket": "x"})
    assert res.status_code == 403


def test_an_admin_token_changes_settings_as_service(client, bare, caller):
    token = create(client, "admin")["token"]
    res = bare.put("/settings/spend", headers=auth(token), json={"daily_spend_cap_usd": 5})
    assert res.status_code == 200, res.text
    rows = sql(
        client,
        "SELECT actor, actor_role FROM settings_events WHERE action = 'spend_cap.set'"
        " AND project_id = %s",
        caller.principal.workspace,
    )
    assert rows[0]["actor_role"] == "service" and rows[0]["actor"].startswith("apitoken:")


def test_tokens_never_manage_tokens(client, bare):
    made = create(client, "admin")
    for res in (
        bare.get("/settings/api-tokens", headers=auth(made["token"])),
        bare.post(
            "/settings/api-tokens",
            headers=auth(made["token"]),
            json={"name": "child", "scopes": ["admin"]},
        ),
        bare.delete(f"/settings/api-tokens/{made['id']}", headers=auth(made["token"])),
    ):
        assert res.status_code == 403 and res.json()["code"] == "token_not_allowed"


def test_tokens_cant_cross_projects(client, bare, caller):
    mine = setup(client)
    token = create(client, "admin")["token"]
    caller.act_as(project="prj_tokens_b", role="owner")
    theirs = setup(client)
    assert bare.get(f"/agents/{theirs['id']}", headers=auth(token)).status_code == 404
    ids = [a["id"] for a in bare.get("/agents", headers=auth(token)).json()["agents"]]
    assert ids == [mine["id"]]


def test_revoked_expired_and_forged_tokens_get_401(client, bare):
    revoked = create(client, "read")
    expired = create(client, "read")
    assert client.delete(f"/settings/api-tokens/{revoked['id']}").status_code == 204
    sql(
        client,
        "UPDATE api_tokens SET created_at = now() - interval '2 days',"
        " expires_at = now() - interval '1 day' WHERE id = %s",
        expired["id"],
    )
    res = bare.get("/agents", headers=auth(revoked["token"]))
    assert res.status_code == 401 and "revoked" in res.json()["detail"]
    res = bare.get("/agents", headers=auth(expired["token"]))
    assert res.status_code == 401 and "expired" in res.json()["detail"]
    good = create(client, "read")["token"]
    forged = good[:-4] + ("AAAA" if not good.endswith("AAAA") else "BBBB")
    for bad in (forged, "tbk_nope", f"tbk_{'0' * 16}_{'a' * 43}"):
        res = bare.get("/agents", headers=auth(bad))
        assert res.status_code == 401 and res.json()["detail"] == "Invalid token", bad
    assert bare.get("/agents", headers=auth(good)).status_code == 200
