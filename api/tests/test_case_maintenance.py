from tests.test_release_api import BETTER_PROMPT, eval_of, new_version, setup
from tests.test_runs_api import run


def test_case_removal_preserves_frozen_results_and_stales_gate(client, caller):
    aid = setup(client)["id"]
    candidate = new_version(client, aid, BETTER_PROMPT)
    old = eval_of(client, aid, candidate["id"])
    assert old["promotable"]
    case = client.get(f"/agents/{aid}/cases").json()["cases"][0]
    url = f"/agents/{aid}/cases/{case['id']}"
    project = caller.principal.workspace
    caller.act_as(project="another")
    assert client.delete(url).status_code == 404
    caller.act_as(project=project)
    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 404
    history = client.get(f"/evals/{old['id']}").json()
    assert history["results"] == old["results"] and not history["promotable"]
    assert client.post(f"/agents/{aid}/promote", json={"eval_id": old["id"]}).status_code == 409
    fresh = eval_of(client, aid, candidate["id"])
    assert fresh["promotable"] and fresh["case_count"] == old["case_count"] - 1
    assert all(row["case_id"] != case["id"] for row in fresh["results"])


def test_saving_an_old_version_is_rejected_after_promotion(client):
    aid = setup(client)["id"]
    source = run(client, aid)
    candidate = new_version(client, aid, BETTER_PROMPT)
    evaluation = eval_of(client, aid, candidate["id"])
    assert client.post(f"/agents/{aid}/promote", json={"eval_id": evaluation["id"]}).is_success
    body = {"run_id": source["id"], "expected_category": "network"}
    response = client.post(f"/agents/{aid}/cases", json=body)
    assert response.status_code == 409 and "older version" in response.json()["detail"]
    fresh = run(client, aid)
    saved = client.post(f"/agents/{aid}/cases", json={**body, "run_id": fresh["id"]}).json()
    assert saved["source_run_id"] == fresh["id"]
    assert client.delete(f"/agents/{aid}/cases/{saved['id']}").status_code == 204
    assert client.get(f"/runs/{fresh['id']}").json()["saved_case_id"] is None
