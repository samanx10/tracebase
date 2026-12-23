"""Per-project runtime settings: read by anyone, changed by admins, audited."""

from app.config import get_settings


def test_admins_override_runtime_settings_and_null_restores_the_default(client, caller):
    defaults = client.get("/settings/runtime").json()
    assert defaults["overrides"] == {
        "eval_concurrency": None,
        "max_queued_jobs": None,
        "run_retention_days": None,
    }
    assert defaults["effective"]["max_queued_jobs"] == get_settings().project_max_queued
    res = client.put("/settings/runtime", json={"eval_concurrency": 2, "run_retention_days": 90})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["effective"]["eval_concurrency"] == 2
    assert body["effective"]["run_retention_days"] == 90
    assert body["overrides"]["max_queued_jobs"] is None
    (event,) = client.get("/settings/events").json()["events"]
    assert event["action"] == "runtime.set" and event["detail"]["eval_concurrency"] == 2
    cleared = client.put("/settings/runtime", json={}).json()
    assert cleared["overrides"]["eval_concurrency"] is None

    project = caller.principal.workspace
    caller.act_as(project=project, role="member")
    assert client.get("/settings/runtime").json()["can_change"] is False
    assert client.put("/settings/runtime", json={"eval_concurrency": 4}).status_code == 403
    assert client.put("/settings/runtime", json={"eval_concurrency": 99}).status_code in (403, 422)


def test_out_of_range_values_are_refused(client):
    assert client.put("/settings/runtime", json={"eval_concurrency": 0}).status_code == 422
    assert client.put("/settings/runtime", json={"max_queued_jobs": 20000}).status_code == 422
