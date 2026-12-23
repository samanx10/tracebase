"""Finding runs: filters, search, keyset pages and totals; the same for approvals."""

from datetime import UTC, datetime, timedelta

from app.runs import decode_cursor, encode_cursor
from tests.conftest import drain
from tests.test_approvals import hold
from tests.test_durability import Model, sql, use
from tests.test_release_api import BETTER_PROMPT, new_version, setup
from tests.test_runs_api import text_turn


def post(client, aid: str, ticket: str) -> str:
    res = client.post(f"/agents/{aid}/runs", json={"ticket": ticket})
    assert res.status_code == 202, res.text
    return res.json()["id"]


def ids(page: dict) -> list[str]:
    return [r["id"] for r in page["runs"]]


def test_pages_walk_every_run_once_newest_first(client):
    aid = setup(client)["id"]
    made = [post(client, aid, f"Ticket number {i}") for i in range(7)]
    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        url = "/runs?limit=3" + (f"&before={cursor}" if cursor else "")
        page = client.get(url).json()
        assert page["total"] == 7
        seen += ids(page)
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == list(reversed(made)) and pages == 3


def test_filters_combine(client):
    aid = setup(client)["id"]
    ok = post(client, aid, "VPN keeps dropping")
    drain(client)
    use(client, Model(text_turn("not json")))
    bad = post(client, aid, "Printer offline")
    drain(client)
    queued = post(client, aid, "Laptop slow")
    other_agent = client.post(
        "/agents",
        json={"name": "B", "slug": "b", "system_prompt": "p", "model": "fake-triage"},
    ).json()["id"]
    elsewhere = post(client, other_agent, "VPN down in Paris")

    def get(query: str) -> list[str]:
        res = client.get("/runs?" + query)
        assert res.status_code == 200, res.text
        return ids(res.json())

    assert get("status=failed") == [bad]
    assert set(get("status=succeeded&status=queued")) == {ok, queued, elsewhere}
    assert get("error_code=invalid_output") == [bad]
    assert get(f"agent_id={aid}&q=vpn") == [ok]
    assert set(get("q=VPN")) == {ok, elsewhere}
    assert get("q=network") == [ok]  # the output text is searched too
    assert get("q=100%25") == []  # LIKE wildcards are literal
    version = client.get(f"/agents/{aid}").json()["live_version_id"]
    assert set(get(f"version_id={version}")) == {ok, bad, queued}
    later = (datetime.now(UTC) + timedelta(minutes=1)).isoformat()
    assert get(f"since={later.replace('+', '%2B')}") == []
    page = client.get(f"/runs?agent_id={aid}&limit=1").json()
    assert page["total"] == 3 and page["next_cursor"]


def test_eval_runs_are_not_traffic(client):
    aid = setup(client)["id"]
    candidate = new_version(client, aid, BETTER_PROMPT)["id"]
    client.post(f"/agents/{aid}/evals", json={"candidate_version_id": candidate})
    drain(client)
    assert client.get("/runs").json() == {"runs": [], "total": 0, "next_cursor": None}


def test_cursors_are_opaque_and_checked(client):
    at = datetime(2026, 12, 23, 10, 0, 0, 123456, tzinfo=UTC)
    assert decode_cursor(encode_cursor(at, "run_abc")) == (at, "run_abc")
    assert client.get("/runs?before=not-a-cursor").status_code == 422
    assert client.get("/runs?status=lost").status_code == 422


def test_runs_with_the_same_timestamp_are_not_skipped(client):
    aid = setup(client)["id"]
    made = [post(client, aid, f"Same time {i}") for i in range(4)]
    sql(client, "UPDATE runs SET created_at = '2026-12-01T00:00:00Z' WHERE agent_id = %s", aid)
    first = client.get("/runs?limit=2").json()
    second = client.get(f"/runs?limit=2&before={first['next_cursor']}").json()
    assert sorted(ids(first) + ids(second)) == sorted(made)
    assert second["next_cursor"] is None


def test_approvals_page_oldest_first_and_filter(client):
    _, first, _ = hold(client)
    sql(client, "UPDATE approvals SET requested_at = now() - interval '1 hour'")
    page = client.get("/approvals?limit=1").json()
    assert page["total"] == 1 and page["approvals"][0]["run_id"] == first
    assert page["next_cursor"] is None
    assert client.get("/approvals?source=conduit").json()["total"] == 0
    agent = page["approvals"][0]["agent_id"]
    assert client.get(f"/approvals?agent_id={agent}").json()["total"] == 1
