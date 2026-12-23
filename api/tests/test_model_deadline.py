import asyncio

import pytest

from app.config import get_settings
from tests.conftest import drain
from tests.test_durability import start
from tests.test_release_api import BETTER_PROMPT, new_version, setup
from tests.test_runs_api import use_model


@pytest.mark.parametrize("kind", ["run", "eval"])
def test_stalled_model_is_cancelled_and_job_terminates(client, monkeypatch, kind):
    aid = setup(client)["id"]
    cancelled = []

    class StalledModel:
        async def generate(self, **kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.append(True)

    use_model(client, StalledModel())
    monkeypatch.setattr(get_settings(), "model_call_timeout_seconds", 0.01)
    # No retries: this is about the deadline itself (retries: test_run_control.py).
    monkeypatch.setattr(get_settings(), "run_max_retries", 0)
    monkeypatch.setattr(get_settings(), "eval_max_retries", 0)
    if kind == "run":
        key = start(client, aid)
    else:
        version = new_version(client, aid, BETTER_PROMPT)
        key = client.post(
            f"/agents/{aid}/evals", json={"candidate_version_id": version["id"]}
        ).json()["id"]

    async def bounded_drain():
        from app.worker import drain as execute

        async with asyncio.timeout(3):
            return await execute(client.app.state.pool, client.app.state.models)

    assert client.portal.call(bounded_drain) == 1
    assert cancelled == [True]
    if kind == "run":
        result = client.get(f"/runs/{key}").json()
        assert result["status"] == "failed" and result["error_code"] == "model_timeout"
        assert all(span["status"] != "running" for span in result["spans"])
    else:
        result = client.get(f"/evals/{key}").json()
        assert result["status"] == "error" and result["verdict"] is None
        assert "model_timeout" in result["error_message"]
    assert drain(client) == 0
