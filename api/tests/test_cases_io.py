"""Cases at scale: import (JSONL, CSV, lines), export round trip, edits that stale
gates, and saving the input of an older version's run."""

import csv
import io
import json

from app.cases_io import MAX_ROWS
from app.runtime.fake_model import FakeModelClient
from app.sample_agent import SAMPLE_TICKET
from tests.test_authoring import create
from tests.test_release_api import BETTER_PROMPT, eval_of, new_version, setup
from tests.test_runs_api import run, use_model


def import_cases(client, agent_id: str, **body):
    return client.post(f"/agents/{agent_id}/cases/import", json=body)


def csv_text(rows: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def test_csv_import_reports_each_bad_row_and_saves_the_good_ones(client):
    agent = setup(client)
    rows = [
        {
            "name": f"Case {i}",
            "input": f"Ticket number {i}",
            "expected_category": "network",
            "must_call": "search_runbooks",
        }
        for i in range(20)
    ]
    rows[3]["input"] = ""
    rows[7]["expected_category"] = "weather"
    rows[11]["must_call"] = "bad tool!"
    content = csv_text(rows)
    dry = import_cases(client, agent["id"], format="csv", content=content, dry_run=True).json()
    assert (dry["rows"], dry["valid"], dry["invalid"], dry["created"]) == (20, 17, 3, 0)
    errors = {r["row"]: r["error"] for r in dry["report"] if not r["ok"]}
    # Row numbers count the header as row 1, as a spreadsheet shows them.
    assert set(errors) == {5, 9, 13}
    assert "empty" in errors[5] and "category" in errors[9] and "tool name" in errors[13]
    assert client.get(f"/agents/{agent['id']}").json()["case_count"] == 3
    done = import_cases(client, agent["id"], format="csv", content=content).json()
    assert done["created"] == 17
    assert all("case_id" in r for r in done["report"] if r["ok"])
    cases = client.get(f"/agents/{agent['id']}/cases").json()["cases"]
    imported = [c for c in cases if c["source"] == "import"]
    assert len(imported) == 17
    assert imported[0]["input"] == {"ticket": "Ticket number 0"}
    assert imported[0]["expected"] == {"category": "network", "must_call": ["search_runbooks"]}
    # Importing the same file again refuses every row as a duplicate.
    again = import_cases(client, agent["id"], format="csv", content=content).json()
    assert again["created"] == 0
    assert all(
        "same input" in r["error"]
        for r in again["report"]
        if not r["ok"] and r["row"] not in (5, 9, 13)
    )


def test_csv_path_columns_become_checks_for_json_agents(client):
    agent = create(client, name="Invoice extractor", template="json-extractor", starter_cases=False)
    content = (
        "name,input,$.invoice_number,$.total,$.due_date\n"
        'One,"Invoice A-1 from X for $5",A-1,5,null\n'
        "Two,Invoice B-2,,,\n"
    )
    res = import_cases(client, agent["id"], format="csv", content=content).json()
    assert res["created"] == 2, res
    cases = client.get(f"/agents/{agent['id']}/cases").json()["cases"]
    assert cases[0]["input"] == {"input": "Invoice A-1 from X for $5"}
    assert cases[0]["expected"] == {
        "checks": [
            {"path": "$.invoice_number", "op": "equals", "value": "A-1"},
            {"path": "$.total", "op": "equals", "value": 5},
            {"path": "$.due_date", "op": "equals", "value": None},
        ]
    }
    # A row that states nothing checks that the output exists (it parsed).
    assert cases[1]["expected"] == {"checks": [{"path": "$", "op": "exists"}]}
    bad = import_cases(client, agent["id"], format="csv", content="question\nhi\n")
    assert bad.json()["report"][0]["error"] == "the header row needs an input column"
    bad = import_cases(client, agent["id"], format="csv", content="input,colour\nhi,red\n")
    assert "unknown columns" in bad.json()["report"][0]["error"]


def test_lines_share_one_expectation(client):
    agent = setup(client)
    res = import_cases(
        client,
        agent["id"],
        format="lines",
        content="Printer jammed\n\nMonitor flickers\n",
        expected_category="hardware",
    ).json()
    assert res["created"] == 2
    cases = client.get(f"/agents/{agent['id']}/cases").json()["cases"][-2:]
    assert [c["expected"] for c in cases] == [{"category": "hardware"}] * 2
    # A triage agent needs an expectation: nothing stated is refused per row.
    res = import_cases(client, agent["id"], format="lines", content="Wifi slow\n").json()
    assert res["created"] == 0 and "correct answer" in res["report"][0]["error"]
    res = import_cases(
        client, agent["id"], format="lines", content="x", expectations={"checks": "nope"}
    )
    assert res.status_code == 422 and res.json()["code"] == "invalid_expectations"


def test_jsonl_import_and_limits(client):
    agent = setup(client)
    lines = [
        json.dumps({"input": "Laptop won't boot", "expected_category": "hardware"}),
        "not json",
        json.dumps(["a list"]),
        json.dumps(
            {
                "ticket": "Can't log in",
                "expectations": {
                    "checks": [
                        {"path": "$.category", "op": "one_of", "value": ["access", "security"]}
                    ]
                },
            }
        ),
        json.dumps({"input": "x", "expected_category": "access", "colour": "red"}),
        json.dumps({"input": "y", "expectations": {"category": "access", "checks": []}}),
    ]
    res = import_cases(client, agent["id"], format="jsonl", content="\n".join(lines)).json()
    assert res["created"] == 2
    errors = {r["row"]: r["error"] for r in res["report"] if not r["ok"]}
    assert set(errors) == {2, 3, 5, 6}
    assert errors[2].startswith("not JSON") and "unknown fields" in errors[5]
    many = "\n".join(f"line {i}" for i in range(MAX_ROWS + 1))
    res = import_cases(client, agent["id"], format="lines", content=many, expected_category="other")
    assert res.status_code == 413 and res.json()["code"] == "too_many_rows"


def test_a_huge_import_is_refused_without_reading_it_all(client):
    from app.cases_io import ImportBody, _rows

    agent = setup(client)
    body = ImportBody(format="lines", content="x\n" * 900_000, expected_category="other")
    rows = _rows(body, MAX_ROWS + 1)
    assert len(rows) == MAX_ROWS + 1  # stopped there: the rest was never turned into rows
    for fmt, content in (
        ("lines", "x\n" * 900_000),
        ("jsonl", '{"input": "x"}\n' * 120_000),
        ("csv", "input\n" + "x\n" * 900_000),
    ):
        res = import_cases(
            client, agent["id"], format=fmt, content=content, expected_category="other"
        )
        assert res.status_code == 413, (fmt, res.text)
        assert res.json()["code"] == "too_many_rows" and str(MAX_ROWS) in res.json()["detail"]


def test_deeply_nested_rows_are_row_errors_not_crashes(client):
    agent = setup(client)
    lines = [
        '{"input": ' + "[" * 20_000 + "]" * 20_000 + "}",  # past most parsers' recursion limit
        json.dumps({"input": {"a": json.loads("[" * 100 + "]" * 100)}}),  # parses, too deep
        json.dumps({"input": "fine", "expected_category": "network"}),
        "\r\n",
        json.dumps({"input": "also fine", "expected_category": "access"}),
    ]
    res = import_cases(client, agent["id"], format="jsonl", content="\n".join(lines))
    assert res.status_code == 200, res.text
    errors = {r["row"]: r["error"] for r in res.json()["report"] if not r["ok"]}
    # How deep json.loads goes before RecursionError depends on the Python build; a row it
    # does parse is refused by our own depth check instead.
    assert errors.pop(1) in ("not JSON (nested too deeply)", "nested more than 64 levels deep")
    assert errors == {2: "nested more than 64 levels deep"}
    assert res.json()["created"] == 2
    content = csv_text(
        [
            {
                "input": "x",
                "expected_category": "network",
                "expectations": "[" * 20_000 + "]" * 20_000,
            }
        ]
    )
    res = import_cases(client, agent["id"], format="csv", content=content)
    assert res.status_code == 200, res.text
    (row,) = res.json()["report"]
    assert not row["ok"]
    assert row["error"] in (
        "expectations must be a JSON object",
        "nested more than 64 levels deep",
    )


def test_export_then_import_round_trips(client):
    agent = setup(client)
    import_cases(
        client,
        agent["id"],
        format="jsonl",
        content=json.dumps(
            {
                "input": {"ticket_id": 7, "text": "VPN"},
                "expectations": {
                    "checks": [{"path": "$.category", "op": "equals", "value": "network"}],
                    "must_not_call": ["reset_password"],
                },
            }
        ),
    )
    res = client.get(f"/agents/{agent['id']}/cases/export.jsonl")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/x-ndjson")
    assert "it-triage-cases.jsonl" in res.headers["content-disposition"]
    other = create(client, name="Copy", system_prompt="Triage.", model="fake:triage")
    copied = import_cases(client, other["id"], format="jsonl", content=res.text).json()
    assert copied["invalid"] == 0 and copied["created"] == 4

    def shape(agent_id):
        cases = client.get(f"/agents/{agent_id}/cases").json()["cases"]
        return [(c["name"], c["input"], c["expected"]) for c in cases]

    assert shape(other["id"]) == shape(agent["id"])
    again = client.get(f"/agents/{other['id']}/cases/export.jsonl").text
    assert again == res.text


def test_editing_a_case_stales_the_gates_that_included_it(client):
    use_model(client, FakeModelClient())
    agent = setup(client)
    v2 = new_version(client, agent["id"], BETTER_PROMPT)
    ev = eval_of(client, agent["id"], v2["id"])
    assert ev["promotable"] is True
    case = client.get(f"/agents/{agent['id']}/cases").json()["cases"][0]
    path = f"/agents/{agent['id']}/cases/{case['id']}"
    renamed = client.patch(path, json={"name": "VPN auth"}).json()
    assert renamed["name"] == "VPN auth" and renamed["updated_at"]
    assert renamed["staled_evals"] == 1
    assert client.get(f"/evals/{ev['id']}").json()["promotable"] is False
    # Changing the category keeps the tool rules; tool lists replace only themselves.
    changed = client.patch(path, json={"expected_category": "access"}).json()
    assert changed["expected"] == {"category": "access", "must_call": ["search_runbooks"]}
    changed = client.patch(path, json={"must_call": []}).json()
    assert changed["expected"] == {"category": "access"}
    checks = {"checks": [{"path": "$.priority", "op": "one_of", "value": ["P1", "P2"]}]}
    changed = client.patch(path, json={"expectations": checks}).json()
    assert changed["expected"] == checks
    bad = client.patch(
        path, json={"expectations": {"checks": [{"path": "category", "op": "equals", "value": 1}]}}
    )
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_expectations"
    assert (
        client.patch(
            f"/agents/{agent['id']}/cases/case_000000000000", json={"name": "x"}
        ).status_code
        == 404
    )


def test_older_version_runs_save_their_input_only(client):
    use_model(client, FakeModelClient())
    agent = setup(client)
    old = run(client, agent["id"], "Printer is on fire")
    v2 = new_version(client, agent["id"], BETTER_PROMPT)
    ev = eval_of(client, agent["id"], v2["id"])
    assert (
        client.post(f"/agents/{agent['id']}/promote", json={"eval_id": ev["id"]}).status_code == 200
    )
    body = {"run_id": old["id"], "expected_category": "hardware", "must_call": ["search_runbooks"]}
    res = client.post(f"/agents/{agent['id']}/cases", json=body)
    assert res.status_code == 409 and res.json()["code"] == "older_version"
    res = client.post(f"/agents/{agent['id']}/cases", json={**body, "input_only": True})
    assert res.status_code == 201, res.text
    case = res.json()
    assert case["input_only"] is True and case["has_recordings"] is False
    assert case["source"] == "run" and case["input"] == {"ticket": "Printer is on fire"}


def test_cases_take_jsonpath_expectations_when_saved_from_a_run(client):
    use_model(client, FakeModelClient())
    agent = setup(client)
    done = run(client, agent["id"], SAMPLE_TICKET)
    checks = {"checks": [{"path": "$.category", "op": "equals", "value": "network"}]}
    res = client.post(
        f"/agents/{agent['id']}/cases", json={"run_id": done["id"], "expectations": checks}
    )
    assert res.status_code == 201 and res.json()["expected"] == checks
    other = run(client, agent["id"], "Mouse broken")
    res = client.post(f"/agents/{agent['id']}/cases", json={"run_id": other["id"]})
    assert res.status_code == 422 and res.json()["code"] == "invalid_expectations"
    both = {"run_id": other["id"], "expected_category": "hardware", "expectations": checks}
    assert client.post(f"/agents/{agent['id']}/cases", json=both).status_code == 422


def test_archived_agents_refuse_case_changes(client):
    agent = setup(client)
    client.patch(f"/agents/{agent['id']}", json={"archived": True})
    res = import_cases(client, agent["id"], format="lines", content="x", expected_category="other")
    assert res.status_code == 409 and res.json()["code"] == "agent_archived"
    # Export still works: the history stays readable.
    assert client.get(f"/agents/{agent['id']}/cases/export.jsonl").status_code == 200
