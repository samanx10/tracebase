"""Per-project quotas (K6): the backlog cap and the creation token bucket."""

import pytest

from app.config import get_settings
from app.deps import Scope
from app.errors import ApiError
from app.quotas import QuotaExceeded, check_demo_cap, check_run_quota
from tests.test_durability import start
from tests.test_release_api import setup


def check(client, project: str, kind: str = "run", role: str = "member", user: str = "u"):
    async def go():
        async with client.app.state.pool.connection() as conn, conn.transaction():
            await check_run_quota(conn, Scope(project, user, role), kind)  # type: ignore[arg-type]

    client.portal.call(go)


def test_the_backlog_cap_counts_queued_and_running_jobs(client, caller, monkeypatch):
    monkeypatch.setattr(get_settings(), "project_max_queued", 3)
    aid = setup(client)["id"]
    for _ in range(3):
        start(client, aid)
    with pytest.raises(QuotaExceeded) as info:
        check(client, caller.principal.workspace)
    assert info.value.status_code == 429 and info.value.code == "quota_exceeded"
    assert "limit is 3" in info.value.message and info.value.headers["Retry-After"] == "30"
    # Another project is unaffected.
    check(client, "prj_unrelated_quota")


def test_a_project_setting_raises_the_backlog_cap(client, caller, monkeypatch):
    from tests.test_durability import sql

    monkeypatch.setattr(get_settings(), "project_max_queued", 1)
    aid = setup(client)["id"]
    start(client, aid)
    project = caller.principal.workspace
    with pytest.raises(QuotaExceeded):
        check(client, project)
    sql(
        client,
        "INSERT INTO project_settings (project_id, max_queued_jobs, updated_by)"
        " VALUES (%s, 5, 'u') ON CONFLICT (project_id) DO UPDATE SET max_queued_jobs = 5",
        project,
    )
    check(client, project)


def test_the_token_bucket_allows_a_burst_then_refills(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "run_rate_burst", 2)
    monkeypatch.setattr(get_settings(), "run_rate_per_minute", 6)  # one every 10 s
    project = "prj_bucket_test_1"
    check(client, project)
    check(client, project)
    with pytest.raises(QuotaExceeded) as info:
        check(client, project)
    assert "Too many runs" in info.value.message
    assert 1 <= info.value.retry_after <= 10
    # Evals have their own bucket.
    check(client, project, "eval")
    from tests.test_durability import sql

    sql(
        client,
        "UPDATE project_rate_buckets SET updated_at = updated_at - interval '11 seconds'"
        " WHERE project_id = %s AND kind = 'run'",
        project,
    )
    check(client, project)


def test_the_quota_response_carries_retry_after(client, caller, monkeypatch):
    monkeypatch.setattr(get_settings(), "project_max_queued", 1)
    aid = setup(client)["id"]
    rid = start(client, aid)
    res = client.post(f"/runs/{rid}/rerun", json={})
    assert res.status_code == 429
    assert res.json()["code"] == "quota_exceeded" and res.json()["retry_after"] == 30
    assert res.headers["Retry-After"] == "30"


def test_demo_sessions_keep_their_fixed_caps(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_run_limit", 0)

    async def go(role: str):
        async with client.app.state.pool.connection() as conn, conn.transaction():
            await check_demo_cap(conn, Scope("demo_x", "demo_user_q", role), "run")  # type: ignore[arg-type]

    client.portal.call(go, "member")  # not a demo: no cap
    with pytest.raises(ApiError) as info:
        client.portal.call(go, "demo")
    assert info.value.code == "demo_limit"
