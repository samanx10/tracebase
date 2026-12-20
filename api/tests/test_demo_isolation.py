from tests.conftest import drain
from tests.test_durability import start
from tests.test_release_api import BETTER_PROMPT, eval_of, new_version
from tests.test_runs_api import load_sample


def test_demo_users_cannot_read_or_mutate_each_others_release_data(client, caller):
    owner = caller.act_as(project="demo", role="demo", sub="first")
    agent = load_sample(client)
    aid = agent["id"]
    version = new_version(client, aid, BETTER_PROMPT)
    evaluation = eval_of(client, aid, version["id"])
    rid = start(client, aid)
    drain(client)
    caller.act_as(project="demo", role="demo", sub="second")
    assert not client.get("/agents").json()["agents"]
    assert not client.get("/runs").json()["runs"]
    assert not client.get("/metrics").json()["versions"]
    for path in (f"/agents/{aid}", f"/runs/{rid}", f"/evals/{evaluation['id']}"):
        assert client.get(path).status_code == 404
    assert client.post(f"/agents/{aid}/rollback").status_code == 404
    assert (
        client.post(f"/agents/{aid}/promote", json={"eval_id": evaluation["id"]}).status_code == 404
    )
    assert (
        client.post(
            f"/agents/{aid}/versions",
            json={
                "system_prompt": "modified",
                "model": "fake-triage",
                "tools": [],
            },
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/agents/{aid}/cases",
            json={
                "run_id": rid,
                "expected_category": "network",
            },
        ).status_code
        == 404
    )
    assert client.post(f"/agents/{aid}/runs", json={"ticket": "another"}).status_code == 404
    own = load_sample(client)
    assert own["id"] != aid
    caller.act_as(project="demo", role="demo", sub=owner.sub)
    assert client.get(f"/agents/{aid}").json()["live_version"] == 1
    assert load_sample(client)["id"] == aid
    assert client.get(f"/agents/{own['id']}").status_code == 404
