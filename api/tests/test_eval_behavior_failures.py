from dataclasses import replace

from app.runtime.fake_model import FakeModelClient
from app.runtime.model import Usage
from tests.test_durability import sql
from tests.test_release_api import BETTER_PROMPT, eval_of, new_version, setup
from tests.test_runs_api import tool_turn, use_model


def test_candidate_token_exhaustion_is_scored_with_forbidden_request_evidence(client):
    aid = setup(client)["id"]
    sql(
        client,
        """UPDATE eval_cases SET expected=expected ||
        '{"must_not_call":["reset_password"]}'::jsonb WHERE agent_id=%s""",
        aid,
    )

    class OverBudget(FakeModelClient):
        async def generate(self, **kwargs):
            if kwargs["system"].endswith("EXHAUST"):
                return replace(
                    tool_turn("reset_password", {"user": "pat@acme.test"}), usage=Usage(40000, 5)
                )
            return await super().generate(**kwargs)

    use_model(client, OverBudget())
    candidate = new_version(client, aid, BETTER_PROMPT + " EXHAUST")
    ev = eval_of(client, aid, candidate["id"])
    assert ev["status"] == "done" and ev["verdict"] == "fail"
    assert any("Forbidden tool requested" in reason for reason in ev["reasons"])
    for case in ev["results"]:
        assert case["candidate_score"] == 0 and case["baseline_score"] == 1
        for trial in case["candidate_trials"]:
            assert trial["detail"]["error_code"] == "budget_exceeded"
            assert trial["detail"]["forbidden_tools"] == ["reset_password"]
