"""tracebase: evaluate an agent version against live, and read the gate's verdict.

    tracebase eval it-triage@v7
    tracebase gate --explain v7 --agent it-triage

Talks to the Tracebase API with a project API token (TRACEBASE_API_URL and
TRACEBASE_TOKEN). The verdict and its reasons are the API's: nothing is judged here.

Exit codes: 0 the gate passed, 1 it blocks (or the pass is out of date), 2 no verdict.
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote, urlencode

VERSION = "0.1.0"
PASSED, BLOCKED, NO_VERDICT = 0, 1, 2
POLL_SECONDS = 3.0
# Answers worth another try while waiting for an eval that is already running.
TRANSIENT = frozenset({429, 502, 503, 504})
MAX_TRANSIENT = 5
# The API lists blocking reasons first, then this summary, then notes.
SUMMARY = "Candidate mean "


class CliError(Exception):
    """Something the person can act on. Printed without a traceback; exits 2."""


class ApiError(CliError):
    def __init__(self, status: int, detail: str, retry_after: float | None = None):
        super().__init__(f"The API answered {status}: {detail}")
        self.status = status
        self.retry_after = retry_after


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """urllib would send the token along to wherever a redirect points."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Api:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._opener = urllib.request.build_opener(_NoRedirects)

    def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        request = urllib.request.Request(
            self.base_url + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": f"tracebase-cli/{VERSION}",
            },
        )
        try:
            with self._opener.open(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise ApiError(exc.code, _detail(exc), _retry_after(exc)) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            reason = getattr(exc, "reason", exc)
            raise CliError(f"Can't reach {self.base_url}: {reason}") from None
        except ValueError:
            raise CliError(f"{self.base_url} didn't answer with JSON. Is it the API?") from None


def _detail(exc: urllib.error.HTTPError) -> str:
    try:
        detail = json.load(exc)["detail"]
    except (ValueError, KeyError, TypeError, OSError):
        return str(exc.reason)
    return detail if isinstance(detail, str) else json.dumps(detail)


def _retry_after(exc: urllib.error.HTTPError) -> float | None:
    try:
        return float(exc.headers.get("Retry-After", ""))
    except ValueError:
        return None


# ---------------------------------------------------------------- agents and versions


def parse_target(target: str | None, default_agent: str | None) -> tuple[str, int | None]:
    """`it-triage@v7`, `v7` (agent from --agent or the environment), or `it-triage`."""
    agent, version = default_agent, None
    if target:
        name, at, tail = target.partition("@")
        if at:
            agent = name
        elif re.fullmatch(r"v?\d+", name):
            tail = name
        else:
            agent = name
        if tail:
            if not re.fullmatch(r"v?\d{1,9}", tail):
                raise CliError(f"{tail!r} isn't a version. Write it like v7.")
            version = int(tail.removeprefix("v"))
        elif at:
            raise CliError("Name a version after the @, like it-triage@v7.")
    if not agent:
        raise CliError("Which agent? Write it-triage@v7, pass --agent, or set TRACEBASE_AGENT.")
    return agent, version


def find_agent(api: Api, name: str) -> dict[str, Any]:
    """The agent with its versions, by slug or id."""
    if re.fullmatch(r"agt_[0-9a-f]{12}", name):
        return api.request("GET", f"/agents/{name}")
    agents = api.request("GET", "/agents")["agents"]
    for agent in agents:
        if agent["slug"] == name:
            return api.request("GET", f"/agents/{agent['id']}")
    known = ", ".join(sorted(a["slug"] for a in agents)[:10]) or "none"
    raise CliError(f"No agent called {name!r} in this project. It has: {known}.")


def latest_eval(api: Api, agent: dict[str, Any], number: int | None) -> dict[str, Any]:
    """The newest eval of a version (or of any version), with its case results."""
    before = None
    while True:
        query = {"limit": 100} | ({"before": before} if before else {})
        page = api.request("GET", f"/agents/{agent['id']}/evals?{urlencode(query)}")
        for ev in page["evals"]:
            if number is None or ev["candidate_version"] == number:
                return api.request("GET", f"/evals/{quote(ev['id'])}")
        before = page["next_cursor"]
        if not before:
            break
    which = f"{agent['slug']}@v{number}" if number else agent["slug"]
    raise CliError(
        f"{which} has no eval yet. Run one: tracebase eval {agent['slug']}@v{number or 'N'}"
    )


# ---------------------------------------------------------------- output


def clean(text: object) -> str:
    """Case names come from users: keep control and escape characters off the terminal."""
    return "".join(c if c.isprintable() else " " for c in str(text))


def usd(value: float) -> str:
    whole, _, places = f"{value:.6f}".partition(".")
    return f"${whole}.{places.rstrip('0').ljust(2, '0')}"


def blockers(ev: dict[str, Any]) -> list[str]:
    reasons = ev["reasons"] or []
    end = next((i for i, r in enumerate(reasons) if r.startswith(SUMMARY)), len(reasons))
    return reasons[:end] if ev["verdict"] == "fail" else []


def notes(ev: dict[str, Any]) -> list[str]:
    return [r for r in (ev["reasons"] or [])[len(blockers(ev)) :]]


def cost_line(ev: dict[str, Any]) -> str:
    before, after = ev.get("baseline_cost_usd"), ev.get("candidate_cost_usd")
    if before is None or after is None:
        return "unknown"
    change = f" ({(after - before) / before * 100:+.1f}%)" if before else ""
    old, new = f"v{ev['baseline_version']}", f"v{ev['candidate_version']}"
    return f"{old} {usd(before)}  →  {new} {usd(after)} per run{change}"


def stats(ev: dict[str, Any]) -> list[str]:
    passed = sum(r["candidate_score"] == 1 for r in ev["results"])
    trials = "1 trial" if ev["trials"] == 1 else f"{ev['trials']} trials"
    return [
        f"cases     {passed}/{len(ev['results'])} passed · {trials} each",
        f"cost      {cost_line(ev)}",
    ]


def failed_cases(ev: dict[str, Any]) -> list[str]:
    """Each case the candidate didn't fully pass: trials passed on both sides, and why."""
    lines = []
    old, new = f"v{ev['baseline_version']}", f"v{ev['candidate_version']}"
    for case in ev["results"]:
        if case["candidate_score"] == 1:
            continue
        sides = []
        for label, side in ((old, "baseline"), (new, "candidate")):
            trials = case[f"{side}_trials"]
            sides.append(f"{label} {sum(t['score'] == 1 for t in trials)}/{len(trials)}")
        checks = (case["candidate_detail"] or {}).get("checks") or {}
        wrong = ", ".join(name for name, ok in checks.items() if not ok)
        line = f"{clean(case['name'])}   {'  ·  '.join(sides)}"
        lines.append(line + (f"  ·  {clean(wrong)}" if wrong else ""))
    return lines


def settled(ev: dict[str, Any]) -> tuple[int, str]:
    """(exit code, what the verdict means for the live version) of a finished eval."""
    old, new = f"v{ev['baseline_version']}", f"v{ev['candidate_version']}"
    if ev["verdict"] != "pass":
        if ev["candidate_is_live"]:
            return BLOCKED, f"FAIL · but {new} is live"
        return BLOCKED, f"FAIL · {new} blocked · {old} stays live"
    if ev["candidate_is_live"]:
        return PASSED, f"PASS · {new} is live"
    if not ev["promotable"]:
        return (
            BLOCKED,
            f"PASS, out of date · live, the cases or the policy changed · eval {new} again",
        )
    return PASSED, f"PASS · {new} can be promoted over {old}"


def unfinished(ev: dict[str, Any]) -> str | None:
    if ev["status"] == "done":
        return None
    if ev["status"] in ("queued", "running"):
        return f"Eval {ev['id']} is still {ev['status']}. Ask again when it finishes."
    why = f": {clean(ev['error_message'])}" if ev["error_message"] else "."
    return f"Eval {ev['id']} ended without a verdict ({ev['status']}){why}"


# ---------------------------------------------------------------- commands


def gate(api: Api, args: argparse.Namespace) -> int:
    name, number = parse_target(args.version, args.agent)
    agent = find_agent(api, name)
    ev = latest_eval(api, agent, number)
    if problem := unfinished(ev):
        raise CliError(problem)
    code, meaning = settled(ev)
    slug = clean(agent["slug"])
    print(f"gate      {slug}  v{ev['candidate_version']} vs v{ev['baseline_version']} (baseline)")
    if args.explain:
        print("\n".join(stats(ev)))
        print()
        for i, reason in enumerate(blockers(ev), 1):
            print(f"FAIL  {i}  {clean(reason)}")
        for note in notes(ev):
            print(f"      -  {clean(note)}")
        if failed := failed_cases(ev):
            print("\nfailed cases")
            print("\n".join(f"  {line}" for line in failed))
        print()
    print(f"verdict   {meaning}")
    return code


def evaluate(api: Api, args: argparse.Namespace) -> int:
    name, number = parse_target(args.version, args.agent)
    agent = find_agent(api, name)
    slug = clean(agent["slug"])
    if number is None:
        raise CliError(f"Which version? Write it like {slug}@v7.")
    version = next((v for v in agent["versions"] if v["number"] == number), None)
    if version is None:
        raise CliError(f"{slug} has no v{number}.")
    started = api.request(
        "POST",
        f"/agents/{agent['id']}/evals",
        {"candidate_version_id": version["id"], "use_cache": not args.fresh},
    )
    print(f"eval      {started['id']}  {slug}@v{number} against live", file=sys.stderr)
    ev = wait(api, started["id"], args.timeout)
    if problem := unfinished(ev):
        raise CliError(problem)
    code, meaning = settled(ev)
    print("\n".join(stats(ev)))
    if reasons := blockers(ev):
        print(f"gate      FAIL  {clean(reasons[0])}")
        if more := len(reasons) - 1:
            s = "" if more == 1 else "s"
            print(f"          {more} more reason{s}: tracebase gate --explain {slug}@v{number}")
    print(f"verdict   {meaning}")
    return code


def wait(api: Api, eval_id: str, timeout: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    failures = 0
    while True:
        pause = POLL_SECONDS
        try:
            ev = api.request("GET", f"/evals/{quote(eval_id)}")
            failures = 0
            if ev["status"] not in ("queued", "running"):
                return ev
        except ApiError as exc:
            failures += 1
            if exc.status not in TRANSIENT or failures > MAX_TRANSIENT:
                raise
            pause = max(pause, exc.retry_after or 0)
        if time.monotonic() + pause > deadline:
            raise CliError(f"Eval {eval_id} hasn't finished after {timeout:g}s. It keeps running.")
        time.sleep(pause)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tracebase",
        description="Evaluate an agent version against live and read the release gate's verdict.",
        epilog="Needs TRACEBASE_API_URL and TRACEBASE_TOKEN (Settings → API tokens)."
        " Exit codes: 0 passed, 1 blocked, 2 no verdict.",
    )
    parser.add_argument("--version", action="version", version=f"tracebase {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("eval", help="run every case on a version and on live, then gate")
    run.add_argument("version", metavar="AGENT@vN", help="for example it-triage@v7")
    run.add_argument("--fresh", action="store_true", help="don't reuse cached trials")
    run.add_argument(
        "--timeout", type=float, default=1800, metavar="SECONDS", help="how long to wait (1800)"
    )
    run.set_defaults(run=evaluate)

    show = commands.add_parser("gate", help="show the latest verdict on a version")
    show.add_argument(
        "version", nargs="?", metavar="vN", help="v7 or it-triage@v7; the newest eval if left out"
    )
    show.add_argument("--explain", action="store_true", help="every reason and failed case")
    show.set_defaults(run=gate)

    agent = os.environ.get("TRACEBASE_AGENT") or os.environ.get("TRACEBASE_AGENT_ID")
    for command in (run, show):
        command.add_argument("--agent", default=agent, help="slug or id (or TRACEBASE_AGENT)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # An arrow on a legacy Windows code page shouldn't end the command.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        url, token = os.environ.get("TRACEBASE_API_URL"), os.environ.get("TRACEBASE_TOKEN")
        if not url or not token:
            raise CliError("Set TRACEBASE_API_URL and TRACEBASE_TOKEN (Settings → API tokens).")
        if not url.startswith(("https://", "http://")):
            raise CliError("TRACEBASE_API_URL must start with https:// (or http:// locally).")
        return args.run(Api(url, token), args)
    except CliError as exc:
        print(f"tracebase: {clean(exc)}", file=sys.stderr)
        return NO_VERDICT
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
