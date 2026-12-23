"""Roles: claim parsing, require_role, admin-only settings, promote access and the audit log.

Members run, build and evaluate; admins and the owner manage workspace keys, the
spend cap, the Conduit connection and who may promote. Every settings change lands
in settings_events, which nothing can rewrite.
"""

import os
from typing import Annotated, LiteralString

import psycopg
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.auth import Principal, current_principal, parse_role
from app.deps import ROLE_RANK, AdminScope, MemberScope, OwnerScope, Scope, require_role
from app.errors import ApiError, api_error_handler
from app.keys import KeyStore, SecretBox
from tests.test_durability import sql
from tests.test_release_api import setup

KEY = "sk-workspace-wwwwwwwwwwwwwww2222"


# ---------------------------------------------------------------- claim parsing


@pytest.mark.parametrize(
    ("claim", "role"),
    [
        (None, "member"),  # tokens minted before roles existed
        ("user", "member"),  # the old default claim value
        ("member", "member"),
        ("admin", "admin"),
        ("owner", "owner"),
        ("demo", "demo"),
    ],
)
def test_role_claims_parse_to_a_role(claim, role):
    assert parse_role(claim) == role


@pytest.mark.parametrize("claim", ["superuser", "Admin", "", 3, ["admin"]])
def test_unknown_role_claims_are_refused(claim):
    with pytest.raises(ValueError):
        parse_role(claim)


def test_roles_are_ordered():
    assert ROLE_RANK["demo"] < ROLE_RANK["member"] < ROLE_RANK["admin"] < ROLE_RANK["owner"]


# ---------------------------------------------------------------- require_role


def gated_app(caller) -> TestClient:
    app = FastAPI()
    app.add_exception_handler(ApiError, api_error_handler)

    @app.get("/member")
    def member(scope: MemberScope) -> dict[str, str]:
        return {"role": scope.role}

    @app.get("/admin")
    def admin(scope: AdminScope) -> dict[str, str]:
        return {"role": scope.role}

    @app.get("/owner")
    def owner(scope: OwnerScope) -> dict[str, str]:
        return {"role": scope.role}

    @app.get("/explicit")
    def explicit(scope: Annotated[Scope, Depends(require_role("admin"))]) -> dict[str, str]:
        return {"project": scope.project}

    app.dependency_overrides[current_principal] = lambda: caller.principal
    return TestClient(app)


@pytest.mark.parametrize(
    ("role", "allowed"),
    [
        ("demo", set()),
        ("member", {"/member"}),
        ("admin", {"/member", "/admin", "/explicit"}),
        ("owner", {"/member", "/admin", "/explicit", "/owner"}),
    ],
)
def test_require_role_admits_that_level_and_above(caller, role, allowed):
    caller.act_as(project="prj_roles", role=role)
    client = gated_app(caller)
    for path in ["/member", "/admin", "/owner", "/explicit"]:
        res = client.get(path)
        if path in allowed:
            assert res.status_code == 200, (path, res.text)
        else:
            assert res.status_code == 403, (path, res.text)
            code = "demo_read_only" if role == "demo" else "role_required"
            assert res.json()["code"] == code


def test_require_role_still_needs_a_project(caller):
    caller.principal = Principal(sub="user_new", role="owner", workspace=None)
    res = gated_app(caller).get("/admin")
    assert res.status_code == 403 and "onboarding" in res.json()["detail"]


def test_owner_only_message_names_the_owner(caller):
    caller.act_as(project="prj_roles", role="admin")
    assert "owner" in gated_app(caller).get("/owner").json()["detail"]


# ---------------------------------------------------------------- admin-only settings


@pytest.fixture
def keys(client) -> KeyStore:
    store = KeyStore(SecretBox(os.urandom(32)))
    client.app.state.keys = store
    return store


def events(client, project: str) -> list[dict]:
    return sql(
        client,
        "SELECT actor, actor_role, action, target, detail FROM settings_events"
        f" WHERE project_id = '{project}' ORDER BY id",
    )


def test_members_set_personal_keys_but_only_admins_touch_workspace_keys(client, caller, keys):
    project = caller.principal.workspace
    caller.act_as(project=project, role="member", sub="user_mia")
    personal = {"key": "sk-personal-aaaaaaaaaaaaaaa1111", "scope": "personal"}
    assert client.put("/settings/model-keys/openai", json=personal).status_code == 200
    res = client.put("/settings/model-keys/openai", json={"key": KEY, "scope": "workspace"})
    assert res.status_code == 403 and res.json()["code"] == "role_required"
    assert client.delete("/settings/model-keys/openai?scope=workspace").status_code == 403
    verify = client.post("/settings/model-keys/openai/verify?scope=workspace")
    assert verify.status_code == 403

    caller.act_as(project=project, role="admin", sub="user_ada")
    assert (
        client.put(
            "/settings/model-keys/openai", json={"key": KEY, "scope": "workspace"}
        ).status_code
        == 200
    )
    caller.act_as(project=project, role="member", sub="user_mia")
    assert client.delete("/settings/model-keys/openai?scope=workspace").status_code == 403
    assert client.delete("/settings/model-keys/openai?scope=personal").status_code == 204

    log = events(client, project)
    assert [(e["actor"], e["actor_role"], e["action"], e["detail"]["scope"]) for e in log] == [
        ("user_mia", "member", "model_key.set", "personal"),
        ("user_ada", "admin", "model_key.set", "workspace"),
        ("user_mia", "member", "model_key.delete", "personal"),
    ]
    assert log[1]["target"] == "openai" and log[1]["detail"]["last4"] == "2222"
    # The log never holds a key, only its last four characters.
    assert all(KEY not in str(e) and "aaaa" not in str(e) for e in log)


def test_spend_cap_is_admin_only_and_audited(client, caller):
    project = caller.principal.workspace
    caller.act_as(project=project, role="member")
    res = client.put("/settings/spend", json={"daily_spend_cap_usd": 5})
    assert res.status_code == 403 and res.json()["code"] == "role_required"
    assert client.get("/settings/spend").status_code == 200

    caller.act_as(project=project, role="admin")
    assert client.put("/settings/spend", json={"daily_spend_cap_usd": 5}).status_code == 200
    assert client.put("/settings/spend", json={"daily_spend_cap_usd": 5}).status_code == 200
    assert client.put("/settings/spend", json={"daily_spend_cap_usd": None}).status_code == 200
    # A save that changes nothing records nothing.
    assert [e["detail"]["daily_spend_cap_usd"] for e in events(client, project)] == [
        {"from": None, "to": "5.00"},
        {"from": "5.00", "to": None},
    ]


def test_conduit_connection_is_admin_only(client, caller):
    project = caller.principal.workspace
    caller.act_as(project=project, role="member")
    body = {"url": "https://conduit.example.com", "client_id": "agt_1", "client_secret": "s" * 20}
    for res in [
        client.put("/settings/conduit", json=body),
        client.delete("/settings/conduit"),
        client.post("/settings/conduit/test"),
    ]:
        assert res.status_code == 403 and res.json()["code"] == "role_required", res.text
    assert client.get("/settings/conduit").status_code == 200
    caller.act_as(project=project, role="demo")
    assert client.put("/settings/conduit", json=body).json()["code"] == "demo_read_only"


# ---------------------------------------------------------------- promote and roll back


def test_members_promote_only_when_the_project_allows_it(client, caller):
    project = caller.principal.workspace
    agent = setup(client)  # as the owner
    other = "evr_000000000000"

    caller.act_as(project=project, role="member", sub="user_mia")
    access = client.get("/settings/release-access").json()
    assert access == {
        "members_may_promote": False,
        "role": "member",
        "can_promote": False,
        "promote_denied_reason": "Only workspace admins can promote or roll back in this project.",
        "can_change": False,
    }
    res = client.post(f"/agents/{agent['id']}/promote", json={"eval_id": other})
    assert res.status_code == 403 and res.json()["code"] == "promote_not_allowed"
    res = client.post(f"/agents/{agent['id']}/rollback")
    assert res.status_code == 403 and res.json()["code"] == "promote_not_allowed"
    res = client.put("/settings/release-access", json={"members_may_promote": True})
    assert res.status_code == 403 and res.json()["code"] == "role_required"
    # Nothing moved.
    assert client.get(f"/agents/{agent['id']}/promotions").json()["promotions"] == []

    caller.act_as(project=project, role="admin", sub="user_ada")
    res = client.put("/settings/release-access", json={"members_may_promote": True})
    assert res.status_code == 200 and res.json()["members_may_promote"] is True

    caller.act_as(project=project, role="member", sub="user_mia")
    assert client.get("/settings/release-access").json()["can_promote"] is True
    # Past the permission check: now it's the gate (no such eval, nothing to roll back).
    assert client.post(f"/agents/{agent['id']}/promote", json={"eval_id": other}).status_code == 404
    assert client.post(f"/agents/{agent['id']}/rollback").status_code == 409

    assert [(e["action"], e["detail"]) for e in events(client, project)] == [
        ("release_access.set", {"members_may_promote": {"from": False, "to": True}}),
    ]


def test_another_projects_agent_is_404_before_any_role_check(client, caller):
    agent = setup(client)
    caller.act_as(project="prj_elsewhere", role="member")
    assert client.post(f"/agents/{agent['id']}/rollback").status_code == 404


def test_demo_sessions_run_the_release_loop_in_their_sandbox(client, caller):
    caller.act_as(project="demo", role="demo", sub="demo_rl")
    agent = setup(client)
    assert client.get("/settings/release-access").json()["can_promote"] is True
    # Allowed to try; refused only because nothing was promoted yet.
    assert client.post(f"/agents/{agent['id']}/rollback").status_code == 409
    res = client.put("/settings/release-access", json={"members_may_promote": True})
    assert res.json()["code"] == "demo_read_only"


# ---------------------------------------------------------------- the audit log


def test_settings_events_are_append_only(client, caller):
    caller.act_as(project=caller.principal.workspace, role="admin")
    client.put("/settings/spend", json={"daily_spend_cap_usd": 7})
    url = client.app.state.pool.conninfo
    statements: list[LiteralString] = [
        "UPDATE settings_events SET actor = 'someone_else'",
        "DELETE FROM settings_events",
        "TRUNCATE settings_events",
    ]
    for statement in statements:
        with psycopg.connect(url) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(statement)


def test_admins_page_through_the_settings_log(client, caller):
    project = caller.principal.workspace
    caller.act_as(project=project, role="admin")
    for cap in [1, 2, 3]:
        client.put("/settings/spend", json={"daily_spend_cap_usd": cap})
    first = client.get("/settings/events?limit=2").json()
    assert [e["detail"]["daily_spend_cap_usd"]["to"] for e in first["events"]] == ["3.00", "2.00"]
    rest = client.get(f"/settings/events?limit=2&before={first['next_before']}").json()
    assert [e["detail"]["daily_spend_cap_usd"]["to"] for e in rest["events"]] == ["1.00"]
    assert rest["next_before"] is None
    # Members can't read it; other projects see none of it.
    caller.act_as(project=project, role="member")
    assert client.get("/settings/events").status_code == 403
    caller.act_as(project="prj_elsewhere", role="owner")
    assert client.get("/settings/events").json()["events"] == []
