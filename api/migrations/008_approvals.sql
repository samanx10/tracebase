ALTER TABLE runs DROP CONSTRAINT runs_status_check,
    ADD CHECK (status IN ('queued','running','waiting_approval','succeeded','failed','cancelled'));
ALTER TABLE jobs DROP CONSTRAINT jobs_status_check,
    ADD CHECK (status IN ('queued','running','waiting_approval','done','failed'));

CREATE OR REPLACE TRIGGER runs_status_transition
    BEFORE UPDATE OF status ON runs
    FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION enforce_status_transition(
        'queued>running','queued>failed','queued>cancelled',
        'running>succeeded','running>failed','running>cancelled',
        'running>waiting_approval','waiting_approval>queued','waiting_approval>cancelled');

CREATE OR REPLACE TRIGGER jobs_status_transition
    BEFORE UPDATE OF status ON jobs
    FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION enforce_status_transition(
        'queued>running','running>queued','running>done','running>failed',
        'running>waiting_approval','waiting_approval>queued','waiting_approval>done');

CREATE TABLE approvals (
    id text PRIMARY KEY,
    run_id text NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
    step integer NOT NULL CHECK (step > 0),
    call_index integer NOT NULL CHECK (call_index >= 0),
    tool text NOT NULL,
    args jsonb NOT NULL,
    requested_at timestamptz NOT NULL DEFAULT now(),
    decision text NOT NULL DEFAULT 'pending' CHECK (decision IN ('pending','approved','denied','cancelled')),
    decided_by text,
    decided_at timestamptz,
    UNIQUE (run_id, step, call_index),
    CHECK ((decision = 'pending') = (decided_at IS NULL)),
    CHECK ((decision = 'pending') = (decided_by IS NULL))
);
CREATE UNIQUE INDEX approvals_pending_idx ON approvals (run_id) WHERE decision = 'pending';
ALTER TABLE spans ALTER COLUMN duration_ms TYPE bigint;
