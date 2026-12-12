-- Durable execution: a job queue with leases, per-run checkpoints, recorded tool
-- executions, and status transitions enforced by the database. See ADR-002.

-- One job per run or eval. Workers claim with FOR UPDATE SKIP LOCKED and hold a lease;
-- a job whose lease expired is claimable again, and the next worker resumes it.
CREATE TABLE jobs (
    id           text PRIMARY KEY,
    run_id       text UNIQUE REFERENCES runs (id) ON DELETE CASCADE,
    eval_id      text UNIQUE REFERENCES eval_runs (id) ON DELETE CASCADE,
    status       text NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued', 'running', 'done', 'failed')),
    attempts     integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
    run_after    timestamptz NOT NULL DEFAULT now(),
    -- Fencing token: new on every claim. Every write made for the job checks it, so a
    -- worker that lost its lease (paused, partitioned) can't write over its successor.
    lease_token  text,
    lease_owner  text,
    lease_until  timestamptz,
    last_error   text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz,
    CHECK (num_nonnulls(run_id, eval_id) = 1),
    CHECK ((status = 'running') = (lease_token IS NOT NULL AND lease_until IS NOT NULL)),
    CHECK (status NOT IN ('done', 'failed') OR finished_at IS NOT NULL)
);

-- The claim query's two paths: queued jobs that are due, and running jobs whose lease expired.
CREATE INDEX jobs_due_idx ON jobs (run_after) WHERE status = 'queued';
CREATE INDEX jobs_lease_idx ON jobs (lease_until) WHERE status = 'running';

-- Where a run resumes: written after every model turn and after each batch of tool calls.
CREATE TABLE run_checkpoints (
    run_id         text PRIMARY KEY REFERENCES runs (id) ON DELETE CASCADE,
    root_span_id   text NOT NULL REFERENCES spans (id) ON DELETE CASCADE,
    -- Model calls made so far; max_steps bounds it.
    step           integer NOT NULL CHECK (step >= 0),
    output_retries integer NOT NULL DEFAULT 0 CHECK (output_retries >= 0),
    -- The conversation, provider-neutral (app/runtime/checkpoint.py).
    messages       jsonb NOT NULL,
    updated_at     timestamptz NOT NULL DEFAULT now()
);

-- Every tool call, keyed by its place in the run, not by the attempt that made it.
-- `started` is written before the tool runs and `done` after, so a resumed run knows
-- whether a call finished (replay the result), never started, or may have half-run.
CREATE TABLE tool_executions (
    run_id      text NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
    step        integer NOT NULL CHECK (step >= 1),
    call_index  integer NOT NULL CHECK (call_index >= 0),
    tool        text NOT NULL,
    args        jsonb NOT NULL,
    status      text NOT NULL CHECK (status IN ('started', 'done')),
    result      jsonb,
    ok          boolean,
    attempts    integer NOT NULL DEFAULT 1 CHECK (attempts >= 1),
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    PRIMARY KEY (run_id, step, call_index),
    CHECK ((status = 'done') = (result IS NOT NULL AND ok IS NOT NULL AND finished_at IS NOT NULL))
);

-- An eval's run for one case on one version. Unique, so a resumed eval finds the run it
-- already started instead of starting another.
ALTER TABLE runs ADD COLUMN eval_case_id text REFERENCES eval_cases (id) ON DELETE CASCADE;
ALTER TABLE runs ADD CONSTRAINT runs_eval_case_version_key
    UNIQUE (eval_id, eval_case_id, version_id);

-- Status machines. A trigger, not a CHECK: a CHECK sees only the new row, and the rule
-- is about the move. Allowed moves are passed as 'from>to' arguments.
CREATE FUNCTION enforce_status_transition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT (OLD.status || '>' || NEW.status) = ANY (TG_ARGV) THEN
        RAISE EXCEPTION 'illegal % status transition: % -> %',
            TG_TABLE_NAME, OLD.status, NEW.status
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER runs_status_transition
    BEFORE UPDATE OF status ON runs
    FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION enforce_status_transition(
        'queued>running', 'queued>failed', 'queued>cancelled',
        'running>succeeded', 'running>failed', 'running>cancelled');

CREATE TRIGGER eval_runs_status_transition
    BEFORE UPDATE OF status ON eval_runs
    FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION enforce_status_transition(
        'queued>running', 'queued>error', 'running>done', 'running>error');

CREATE TRIGGER jobs_status_transition
    BEFORE UPDATE OF status ON jobs
    FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION enforce_status_transition(
        'queued>running', 'running>queued', 'running>done', 'running>failed');

-- Work stranded by the in-process executor this replaces: give it to the queue. Eval case
-- runs predate eval_case_id, so a resumed eval can't find them; it starts fresh ones.
UPDATE runs SET status = 'failed', error_code = 'worker_lost', finished_at = now(),
    error_message = 'Interrupted before runs were durable; the eval re-runs this case.'
WHERE eval_id IS NOT NULL AND status IN ('queued', 'running');

INSERT INTO jobs (id, run_id)
SELECT 'job_' || substr(md5(id), 1, 12), id FROM runs
WHERE status IN ('queued', 'running') AND eval_id IS NULL;

INSERT INTO jobs (id, eval_id)
SELECT 'job_' || substr(md5(id), 1, 12), id FROM eval_runs
WHERE status IN ('queued', 'running');
