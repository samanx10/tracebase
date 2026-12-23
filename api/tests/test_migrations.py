"""Schema tests against a real Postgres: the constraints are the point, so no mocks.

Each test session creates a throwaway database next to the dev one and drops it
afterwards. Skips (instead of failing) when Postgres isn't running.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import psycopg
import pytest
from psycopg import errors, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.config import get_settings
from app.migrate import migrate, pending


def _admin_url() -> str:
    return make_conninfo(get_settings().database_url, dbname="postgres")


@pytest.fixture(scope="module")
def db_url() -> Iterator[str]:
    name = f"tracebase_test_{uuid.uuid4().hex[:8]}"
    try:
        admin = psycopg.connect(_admin_url(), autocommit=True, connect_timeout=10)
    except psycopg.OperationalError as exc:
        pytest.skip(f"Postgres unreachable ({exc}). Run: docker compose up -d --wait")
    with admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    url = make_conninfo(get_settings().database_url, dbname=name)
    try:
        yield url
    finally:
        with psycopg.connect(_admin_url(), autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )


@pytest.fixture(scope="module")
def migrated(db_url: str) -> str:
    migrate(db_url)
    return db_url


@pytest.fixture
def conn(migrated: str) -> Iterator[psycopg.Connection]:
    # Every test runs in a transaction that is rolled back, so tests can't see each other.
    with psycopg.connect(migrated) as c:
        yield c
        c.rollback()


def seed_agent(conn: psycopg.Connection, project: str = "prj_a") -> tuple[str, str]:
    """An agent with its live v1, inserted the way the API will: both in one transaction."""
    agent_id, version_id = f"agt_{uuid.uuid4().hex[:8]}", f"ver_{uuid.uuid4().hex[:8]}"
    conn.execute(
        "INSERT INTO agents (id, project_id, slug, name, live_version_id, created_by)"
        " VALUES (%s, %s, %s, 'IT triage', %s, 'user_1')",
        (agent_id, project, f"it-triage-{agent_id[-4:]}", version_id),
    )
    conn.execute(
        "INSERT INTO agent_versions (id, agent_id, number, system_prompt, model, tools,"
        " max_steps, content_hash, created_by)"
        " VALUES (%s, %s, 1, 'You triage IT tickets.', 'fake-triage', '{search_runbooks}', 6,"
        " 'abc', 'user_1')",
        (version_id, agent_id),
    )
    return agent_id, version_id


def seed_run(conn: psycopg.Connection, agent_id: str, version_id: str) -> str:
    run_id = f"run_{uuid.uuid4().hex[:8]}"
    conn.execute(
        "INSERT INTO runs (id, project_id, agent_id, version_id, input, created_by)"
        " VALUES (%s, 'prj_a', %s, %s, '{\"ticket\": \"VPN down\"}', 'user_1')",
        (run_id, agent_id, version_id),
    )
    return run_id


def test_migrations_apply_once_and_are_recorded(db_url: str):
    first = migrate(db_url)
    second = migrate(db_url)
    assert "001_core" in first or first == []  # module fixture may have applied it already
    assert second == []
    with psycopg.connect(db_url) as c:
        assert pending(c) == []
        tables = {
            r[0]
            for r in c.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
            )
        }
    assert {"agents", "agent_versions", "runs", "spans", "schema_migrations"} <= tables
    assert {"eval_cases", "eval_runs", "eval_results", "promotions"} <= tables


def test_agent_and_live_version_insert_in_one_transaction(conn):
    agent_id, version_id = seed_agent(conn)
    row = conn.execute("SELECT live_version_id FROM agents WHERE id = %s", (agent_id,)).fetchone()
    assert row == (version_id,)


def test_live_pointer_must_reference_a_real_version(conn):
    conn.execute(
        "INSERT INTO agents (id, project_id, slug, name, live_version_id, created_by)"
        " VALUES ('agt_x', 'prj_a', 'orphan', 'Orphan', 'ver_missing', 'user_1')"
    )
    # Deferred FK: checked at commit, not at insert.
    with pytest.raises(errors.ForeignKeyViolation):
        conn.commit()


def test_version_numbers_are_unique_per_agent(conn):
    agent_id, _ = seed_agent(conn)
    with pytest.raises(errors.UniqueViolation):
        conn.execute(
            "INSERT INTO agent_versions (id, agent_id, number, system_prompt, model, max_steps,"
            " content_hash, created_by) VALUES ('ver_dup', %s, 1, 'p', 'm', 6, 'h', 'user_1')",
            (agent_id,),
        )


def test_slug_is_unique_per_project_but_reusable_across_projects(conn):
    conn.execute(
        "INSERT INTO agents (id, project_id, slug, name, created_by)"
        " VALUES ('agt_1', 'prj_a', 'triage', 'A', 'u'), ('agt_2', 'prj_b', 'triage', 'B', 'u')"
    )
    with pytest.raises(errors.UniqueViolation):
        conn.execute(
            "INSERT INTO agents (id, project_id, slug, name, created_by)"
            " VALUES ('agt_3', 'prj_a', 'triage', 'C', 'u')"
        )


@pytest.mark.parametrize("slug", ["Has Caps", "-leading-dash", "", "a" * 64])
def test_bad_slugs_are_rejected(conn, slug):
    with pytest.raises(errors.CheckViolation):
        conn.execute(
            "INSERT INTO agents (id, project_id, slug, name, created_by)"
            " VALUES ('agt_s', 'prj_a', %s, 'A', 'u')",
            (slug,),
        )


def test_unknown_run_status_is_rejected(conn):
    agent_id, version_id = seed_agent(conn)
    run_id = seed_run(conn, agent_id, version_id)
    with pytest.raises(errors.CheckViolation):
        conn.execute("UPDATE runs SET status = 'paused' WHERE id = %s", (run_id,))


def test_finished_run_needs_finished_at_and_failure_needs_a_code(conn):
    agent_id, version_id = seed_agent(conn)
    run_id = seed_run(conn, agent_id, version_id)
    conn.execute("UPDATE runs SET status = 'running' WHERE id = %s", (run_id,))
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute("UPDATE runs SET status = 'succeeded' WHERE id = %s", (run_id,))
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute(
            "UPDATE runs SET status = 'failed', finished_at = now() WHERE id = %s", (run_id,)
        )
    conn.execute(
        "UPDATE runs SET status = 'failed', finished_at = now(), error_code = 'max_steps'"
        " WHERE id = %s",
        (run_id,),
    )


def test_spans_form_a_tree_and_vanish_with_their_run(conn):
    agent_id, version_id = seed_agent(conn)
    run_id = seed_run(conn, agent_id, version_id)
    now = datetime.now(UTC)
    conn.execute(
        "INSERT INTO spans (id, run_id, seq, kind, name, status, started_at)"
        " VALUES ('spn_root', %s, 0, 'agent', 'agent.run', 'running', %s)",
        (run_id, now),
    )
    conn.execute(
        "INSERT INTO spans (id, run_id, parent_id, seq, kind, name, status, started_at,"
        " ended_at, duration_ms)"
        " VALUES ('spn_llm', %s, 'spn_root', 1, 'llm', 'llm.generate', 'ok', %s, %s, 12)",
        (run_id, now, now),
    )
    with pytest.raises(errors.UniqueViolation), conn.transaction():
        conn.execute(
            "INSERT INTO spans (id, run_id, seq, kind, name, status, started_at)"
            " VALUES ('spn_dup', %s, 1, 'tool', 't', 'running', %s)",
            (run_id, now),
        )
    with pytest.raises(errors.CheckViolation), conn.transaction():
        # A finished span must say when it ended.
        conn.execute(
            "INSERT INTO spans (id, run_id, seq, kind, name, status, started_at)"
            " VALUES ('spn_bad', %s, 2, 'tool', 't', 'ok', %s)",
            (run_id, now),
        )
    conn.execute("DELETE FROM runs WHERE id = %s", (run_id,))
    left = conn.execute("SELECT count(*) FROM spans WHERE run_id = %s", (run_id,)).fetchone()
    assert left == (0,)


def test_unknown_cost_is_null_not_zero(conn):
    agent_id, version_id = seed_agent(conn)
    run_id = seed_run(conn, agent_id, version_id)
    row = conn.execute("SELECT cost_usd FROM runs WHERE id = %s", (run_id,)).fetchone()
    assert row == (None,)


def test_admin_url_targets_postgres_db():
    assert conninfo_to_dict(_admin_url())["dbname"] == "postgres"


# ---------------------------------------------------------------- 002: release loop


def seed_v2(conn: psycopg.Connection, agent_id: str) -> str:
    version_id = f"ver_{uuid.uuid4().hex[:8]}"
    conn.execute(
        "INSERT INTO agent_versions (id, agent_id, number, system_prompt, model, max_steps,"
        " content_hash, created_by) VALUES (%s, %s, 2, 'p2', 'fake-triage', 6, 'h2', 'u')",
        (version_id, agent_id),
    )
    return version_id


def seed_eval(conn: psycopg.Connection, agent_id: str, cand: str, base: str) -> str:
    eval_id = f"evr_{uuid.uuid4().hex[:8]}"
    conn.execute(
        "INSERT INTO eval_runs (id, project_id, agent_id, candidate_version_id,"
        " baseline_version_id, created_by) VALUES (%s, 'prj_a', %s, %s, %s, 'u')",
        (eval_id, agent_id, cand, base),
    )
    return eval_id


def test_an_eval_compares_two_different_versions(conn):
    agent_id, v1 = seed_agent(conn)
    with pytest.raises(errors.CheckViolation):
        seed_eval(conn, agent_id, v1, v1)


def test_an_eval_has_a_verdict_exactly_when_done(conn):
    agent_id, v1 = seed_agent(conn)
    eval_id = seed_eval(conn, agent_id, seed_v2(conn, agent_id), v1)
    conn.execute("UPDATE eval_runs SET status = 'running' WHERE id = %s", (eval_id,))
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute(
            "UPDATE eval_runs SET status = 'done', finished_at = now() WHERE id = %s", (eval_id,)
        )
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute("UPDATE eval_runs SET verdict = 'pass' WHERE id = %s", (eval_id,))
    conn.execute(
        "UPDATE eval_runs SET status = 'done', verdict = 'pass', finished_at = now() WHERE id = %s",
        (eval_id,),
    )


def test_a_run_becomes_a_case_at_most_once(conn):
    agent_id, v1 = seed_agent(conn)
    run_id = seed_run(conn, agent_id, v1)
    insert = (
        "INSERT INTO eval_cases (id, project_id, agent_id, name, input, expected, source_run_id,"
        " created_by) VALUES (%s, 'prj_a', %s, 'n', '{}', '{}', %s, 'u')"
    )
    conn.execute(insert, ("case_1", agent_id, run_id))
    with pytest.raises(errors.UniqueViolation):
        conn.execute(insert, ("case_2", agent_id, run_id))


def test_a_promotion_needs_an_eval_but_a_rollback_does_not(conn):
    agent_id, v1 = seed_agent(conn)
    v2 = seed_v2(conn, agent_id)
    insert = (
        "INSERT INTO promotions (id, agent_id, kind, from_version_id, to_version_id, created_by)"
        " VALUES (%s, %s, %s, %s, %s, 'u')"
    )
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute(insert, ("prm_1", agent_id, "promote", v1, v2))
    conn.execute(insert, ("prm_2", agent_id, "rollback", v2, v1))


# ---------------------------------------------------------------- 003: durable runs


def test_run_status_moves_only_forward(conn):
    agent_id, v1 = seed_agent(conn)
    run_id = seed_run(conn, agent_id, v1)
    with pytest.raises(errors.CheckViolation, match="queued -> succeeded"), conn.transaction():
        conn.execute(
            "UPDATE runs SET status = 'succeeded', finished_at = now() WHERE id = %s", (run_id,)
        )
    conn.execute("UPDATE runs SET status = 'running' WHERE id = %s", (run_id,))
    conn.execute(
        "UPDATE runs SET status = 'succeeded', finished_at = now() WHERE id = %s", (run_id,)
    )
    # A finished run stays finished: a late or duplicate worker can't reopen it.
    with pytest.raises(errors.CheckViolation, match="succeeded -> running"), conn.transaction():
        conn.execute("UPDATE runs SET status = 'running' WHERE id = %s", (run_id,))
    # Writes that don't change the status are not transitions.
    conn.execute("UPDATE runs SET output = '{}' WHERE id = %s", (run_id,))


def test_a_job_targets_exactly_one_run_or_eval_once(conn):
    agent_id, v1 = seed_agent(conn)
    run_id = seed_run(conn, agent_id, v1)
    conn.execute("INSERT INTO jobs (id, run_id) VALUES ('job_1', %s)", (run_id,))
    with pytest.raises(errors.UniqueViolation), conn.transaction():
        conn.execute("INSERT INTO jobs (id, run_id) VALUES ('job_2', %s)", (run_id,))
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute("INSERT INTO jobs (id, project_id) VALUES ('job_3', 'prj_a')")
    # Nothing to execute means no project to take either.
    with pytest.raises(errors.NotNullViolation), conn.transaction():
        conn.execute("INSERT INTO jobs (id) VALUES ('job_4')")


def test_a_job_takes_its_runs_project(conn):
    agent_id, v1 = seed_agent(conn, project="prj_jobs")
    run_id = seed_run(conn, agent_id, v1)
    conn.execute("INSERT INTO jobs (id, run_id) VALUES ('job_p', %s)", (run_id,))
    (project,) = conn.execute("SELECT project_id FROM jobs WHERE id = 'job_p'").fetchone()
    assert (
        project
        == conn.execute("SELECT project_id FROM runs WHERE id = %s", (run_id,)).fetchone()[0]
    )


def test_eval_status_can_be_cancelled_and_resumed_but_not_rewritten(conn):
    agent_id, v1 = seed_agent(conn)
    v2 = f"ver_{uuid.uuid4().hex[:8]}"
    conn.execute(
        "INSERT INTO agent_versions (id, agent_id, number, system_prompt, model, max_steps,"
        " content_hash, created_by) VALUES (%s, %s, 2, 'p', 'm', 3, 'h2', 'u')",
        (v2, agent_id),
    )
    eval_id = f"evr_{uuid.uuid4().hex[:8]}"
    conn.execute(
        "INSERT INTO eval_runs (id, project_id, agent_id, candidate_version_id,"
        " baseline_version_id, created_by) VALUES (%s, 'prj_a', %s, %s, %s, 'u')",
        (eval_id, agent_id, v2, v1),
    )
    with pytest.raises(errors.CheckViolation), conn.transaction():
        # cancelled needs finished_at
        conn.execute("UPDATE eval_runs SET status = 'cancelled' WHERE id = %s", (eval_id,))
    conn.execute(
        "UPDATE eval_runs SET status = 'cancelled', finished_at = now() WHERE id = %s", (eval_id,)
    )
    conn.execute(
        "UPDATE eval_runs SET status = 'queued', finished_at = NULL WHERE id = %s", (eval_id,)
    )
    conn.execute("UPDATE eval_runs SET status = 'running' WHERE id = %s", (eval_id,))
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute("UPDATE eval_runs SET status = 'queued' WHERE id = %s", (eval_id,))


def test_a_running_job_holds_a_lease(conn):
    agent_id, v1 = seed_agent(conn)
    conn.execute(
        "INSERT INTO jobs (id, run_id) VALUES ('job_1', %s)", (seed_run(conn, agent_id, v1),)
    )
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute("UPDATE jobs SET status = 'running' WHERE id = 'job_1'")
    conn.execute(
        "UPDATE jobs SET status = 'running', lease_token = 't', lease_until = now()"
        " WHERE id = 'job_1'"
    )


def test_a_tool_execution_is_keyed_by_its_place_in_the_run(conn):
    agent_id, v1 = seed_agent(conn)
    run_id = seed_run(conn, agent_id, v1)
    insert = (
        "INSERT INTO tool_executions (run_id, step, call_index, tool, args, status)"
        " VALUES (%s, 1, 0, 'search_runbooks', '{}', 'started')"
    )
    conn.execute(insert, (run_id,))
    with pytest.raises(errors.UniqueViolation), conn.transaction():
        conn.execute(insert, (run_id,))
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute("UPDATE tool_executions SET status = 'done' WHERE run_id = %s", (run_id,))


def test_upgrade_existing_eval_and_freeze_snapshot(conn):
    from app.migrate import MIGRATIONS_DIR

    conn.execute("CREATE SCHEMA legacy")
    conn.execute("SET LOCAL search_path TO legacy")
    for path in sorted(MIGRATIONS_DIR.glob("00[1-6]_*.sql")):
        conn.execute(path.read_text())
    aid, live = seed_agent(conn)
    eid = seed_eval(conn, aid, seed_v2(conn, aid), live)
    rid = seed_run(conn, aid, live)
    conn.execute(
        """INSERT INTO eval_cases (id,project_id,agent_id,name,input,expected,created_by)
           VALUES ('case_1','prj_a',%s,'VPN','{}','{"category":"network"}','u')""",
        (aid,),
    )
    conn.execute("UPDATE runs SET eval_id=%s,eval_case_id='case_1' WHERE id=%s", (eid, rid))
    conn.execute(
        """INSERT INTO eval_results (eval_id,case_id,version_id,run_id,scorer,score)
           VALUES (%s,'case_1',%s,%s,'category_match',1)""",
        (eid, live, rid),
    )
    conn.execute("UPDATE eval_runs SET status='running'")
    conn.execute("UPDATE eval_runs SET status='done', verdict='pass',finished_at=now()")
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    conn.execute((MIGRATIONS_DIR / "007_eval_trials.sql").read_text())
    assert conn.execute(
        """SELECT trials,trial,cached,cache_key,name FROM eval_runs e
           JOIN eval_results r ON r.eval_id=e.id JOIN eval_suite s USING(eval_id,case_id)"""
    ).fetchone() == (1, 1, False, None, "VPN")
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute("UPDATE eval_suite SET expected='{}'")
    with pytest.raises(errors.CheckViolation), conn.transaction():
        conn.execute("UPDATE eval_runs SET trials=3")
