-- Run control: cancel and resume, provider retries, fair claiming across projects,
-- creation quotas, and the indexes behind the filtered runs list.

-- Cancel. A queued run or eval is cancelled at once. A running one gets
-- cancel_requested_at, which the worker checks before each model turn and tool batch.
ALTER TABLE runs
    ADD COLUMN cancel_requested_at timestamptz,
    ADD COLUMN cancel_requested_by text;

ALTER TABLE eval_runs
    ADD COLUMN cancel_requested_at timestamptz,
    ADD COLUMN cancel_requested_by text,
    -- How many times a person resumed it after an error or a cancel.
    ADD COLUMN resumes integer NOT NULL DEFAULT 0 CHECK (resumes >= 0);

ALTER TABLE eval_runs DROP CONSTRAINT eval_runs_status_check,
    ADD CONSTRAINT eval_runs_status_check
        CHECK (status IN ('queued', 'running', 'done', 'error', 'cancelled')),
    ADD CONSTRAINT eval_runs_cancelled_finished
        CHECK (status <> 'cancelled' OR finished_at IS NOT NULL);

-- error and cancelled can go back to queued: "Resume eval" keeps every scored trial.
CREATE OR REPLACE TRIGGER eval_runs_status_transition
    BEFORE UPDATE OF status ON eval_runs
    FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION enforce_status_transition(
        'queued>running', 'queued>error', 'running>done', 'running>error',
        'queued>cancelled', 'running>cancelled', 'error>queued', 'cancelled>queued');

-- queued>done: a queued job whose run or eval was cancelled. done/failed>queued: a
-- resumed eval reuses its one job row (jobs.eval_id is unique).
CREATE OR REPLACE TRIGGER jobs_status_transition
    BEFORE UPDATE OF status ON jobs
    FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION enforce_status_transition(
        'queued>running', 'running>queued', 'running>done', 'running>failed',
        'running>waiting_approval', 'waiting_approval>queued', 'waiting_approval>done',
        'queued>done', 'done>queued', 'failed>queued');

-- Provider hiccups (429, 5xx, timeouts) hand the job back with a backoff. They count
-- here, not in `attempts`, which stays the allowance for workers dying mid-job.
ALTER TABLE jobs ADD COLUMN retries integer NOT NULL DEFAULT 0 CHECK (retries >= 0);

-- Fair claiming: the claim skips projects that already have PROJECT_MAX_RUNNING jobs
-- running, so one project's backlog can't hold up everyone else's.
ALTER TABLE jobs ADD COLUMN project_id text;
UPDATE jobs j SET project_id = coalesce(
    (SELECT r.project_id FROM runs r WHERE r.id = j.run_id),
    (SELECT e.project_id FROM eval_runs e WHERE e.id = j.eval_id));
ALTER TABLE jobs ALTER COLUMN project_id SET NOT NULL;

-- A job always belongs to its run's or eval's project; whoever inserts it needn't say.
CREATE FUNCTION jobs_project() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.project_id := coalesce(
        NEW.project_id,
        (SELECT project_id FROM runs WHERE id = NEW.run_id),
        (SELECT project_id FROM eval_runs WHERE id = NEW.eval_id));
    RETURN NEW;
END;
$$;
CREATE TRIGGER jobs_project BEFORE INSERT ON jobs
    FOR EACH ROW EXECUTE FUNCTION jobs_project();
CREATE INDEX jobs_project_running_idx ON jobs (project_id) WHERE status = 'running';
CREATE INDEX jobs_project_backlog_idx ON jobs (project_id)
    WHERE status IN ('queued', 'running');

-- Token buckets on run and eval creation, per project (app/quotas.py).
CREATE TABLE project_rate_buckets (
    project_id text NOT NULL,
    kind       text NOT NULL CHECK (kind IN ('run', 'eval')),
    tokens     double precision NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (project_id, kind)
);

-- The runs list: traffic only (eval runs are listed on their eval), newest first,
-- with the id as a tie-break for the keyset cursor.
CREATE INDEX runs_traffic_idx ON runs (project_id, created_at DESC, id DESC)
    WHERE eval_id IS NULL;
-- Pending approvals, oldest first, for the approvals list and its cursor.
CREATE INDEX approvals_pending_list_idx ON approvals (requested_at, id)
    WHERE decision = 'pending';
