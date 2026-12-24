"""The `tracebase` command (cli/tracebase_cli.py) against the real API and its token auth."""

import importlib.util
import json
from pathlib import Path

import pytest
from werkzeug import Response

from tests.conftest import drain
from tests.test_api_tokens import auth, create
from tests.test_release_api import BETTER_PROMPT, BROKEN_PROMPT, eval_of, new_version, setup

CLI_PATH = Path(__file__).parents[2] / "cli" / "tracebase_cli.py"
spec = importlib.util.spec_from_file_location("tracebase_cli", CLI_PATH)
assert spec and spec.loader
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


@pytest.fixture
def tb(client, monkeypatch, capsys):
    """Runs the command with a real token; requests go to the app instead of the network."""
    agent = setup(client)
    token = create(client, "read", "evals:write")["token"]
    monkeypatch.setenv("TRACEBASE_API_URL", "https://api.test")
    monkeypatch.setenv("TRACEBASE_TOKEN", token)
    monkeypatch.delenv("TRACEBASE_AGENT", raising=False)
    monkeypatch.delenv("TRACEBASE_AGENT_ID", raising=False)

    def request(self, method, path, body=None):
        res = client.request(method, path, json=body, headers=auth(self.token))
        if res.status_code >= 400:
            raise cli.ApiError(res.status_code, res.json()["detail"])
        return res.json()

    monkeypatch.setattr(cli.Api, "request", request)
    # Waiting is when the worker gets to run.
    monkeypatch.setattr(cli.time, "sleep", lambda _s: drain(client))

    def run(*argv: str) -> tuple[int, str, str]:
        code = cli.main(argv)
        out = capsys.readouterr()
        return code, out.out, out.err

    run.agent = agent  # type: ignore[attr-defined]
    return run


def test_eval_waits_then_passes_and_gate_agrees(client, tb):
    aid, slug = tb.agent["id"], tb.agent["slug"]
    new_version(client, aid, BETTER_PROMPT)
    code, out, err = tb("eval", f"{slug}@v2")
    assert code == 0 and "evr_" in err
    assert "cases     3/3 passed · 3 trials each" in out
    assert "PASS · v2 can be promoted over v1" in out
    code, out, _ = tb("gate", "v2", "--agent", aid)
    assert code == 0 and "PASS" in out
    # A pass stops counting once the cases change.
    case = client.get(f"/agents/{aid}/cases").json()["cases"][0]
    client.delete(f"/agents/{aid}/cases/{case['id']}")
    code, out, _ = tb("gate", f"{slug}@v2")
    assert code == 1 and "out of date" in out


def test_gate_explain_lists_the_apis_reasons_in_order(client, tb, monkeypatch):
    aid = tb.agent["id"]
    ev = eval_of(client, aid, new_version(client, aid, BROKEN_PROMPT)["id"])
    monkeypatch.setenv("TRACEBASE_AGENT", tb.agent["slug"])
    code, out, _ = tb("gate", "--explain", "v2")
    assert code == 1
    blocking = [line[9:] for line in out.splitlines() if line.startswith("FAIL")]
    assert blocking == ev["reasons"][: len(blocking)] and len(blocking) == 2
    assert blocking[0].startswith("Regressed: Phishing") and blocking[1].startswith("Mean drop")
    assert "Phishing email reported   v1 3/3  ·  v2 0/3  ·  category_match" in out
    assert "verdict   FAIL · v2 blocked · v1 stays live" in out
    code, out, _ = tb("eval", "v2")
    assert code == 1 and "1 more reason: tracebase gate --explain" in out


@pytest.mark.parametrize(
    ("argv", "says"),
    [
        (("gate", "nope@v1"), "No agent called 'nope'"),
        (("gate", "v9"), "Which agent?"),
        (("eval", "{slug}@v9"), "has no v9"),
        (("eval", "{slug}@latest"), "isn't a version"),
        (("eval", "{slug}"), "Which version?"),
        (("eval", "{slug}@v1"), "already live"),
        (("gate", "{slug}@v1"), "has no eval yet"),
    ],
)
def test_no_verdict_exits_2_and_says_why(tb, argv, says):
    code, out, err = tb(*(a.replace("{slug}", tb.agent["slug"]) for a in argv))
    assert code == 2 and says in err and out == ""


def test_a_queued_eval_has_no_verdict_yet(client, tb):
    aid = tb.agent["id"]
    v2 = new_version(client, aid, BETTER_PROMPT)["id"]
    client.post(f"/agents/{aid}/evals", json={"candidate_version_id": v2})
    code, _, err = tb("gate", "v2", "--agent", aid)
    assert code == 2 and "still queued" in err


def test_control_characters_never_reach_the_terminal():
    assert cli.clean("case\x1b[2J\r\nPASS") == "case [2J  PASS"


def test_http_errors_are_readable_and_redirects_never_get_the_token(httpserver, monkeypatch):
    seen = []

    def elsewhere(request):
        seen.append(dict(request.headers))
        return Response("{}")

    httpserver.expect_request("/elsewhere").respond_with_handler(elsewhere)
    httpserver.expect_request("/agents").respond_with_response(
        Response(status=302, headers={"Location": httpserver.url_for("/elsewhere")})
    )
    httpserver.expect_request("/evals/x").respond_with_data(
        json.dumps({"detail": "Slow down"}), status=429, headers={"Retry-After": "7"}
    )
    httpserver.expect_request("/html").respond_with_data("<html>")
    api = cli.Api(httpserver.url_for("/"), "tbk_secret")
    with pytest.raises(cli.ApiError, match="302"):
        api.request("GET", "/agents")
    assert seen == []
    with pytest.raises(cli.ApiError, match="Slow down") as caught:
        api.request("GET", "/evals/x")
    assert caught.value.retry_after == 7
    with pytest.raises(cli.CliError, match="JSON"):
        api.request("GET", "/html")
    # Waiting gives up on an API that never recovers.
    monkeypatch.setattr(cli.time, "sleep", lambda _s: None)
    with pytest.raises(cli.ApiError, match="429"):
        cli.wait(api, "x", 60)
