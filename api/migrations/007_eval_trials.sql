-- Preserve historical results as single trials. New evaluations always use three.
ALTER TABLE eval_runs
    ADD COLUMN trials integer NOT NULL DEFAULT 1 CHECK (trials IN (1, 3)),
    ADD COLUMN use_cache boolean NOT NULL DEFAULT true,
    ADD COLUMN tolerance numeric(5,4) NOT NULL DEFAULT 0 CHECK (tolerance BETWEEN 0 AND 1);
ALTER TABLE eval_runs ALTER COLUMN trials SET DEFAULT 3;

CREATE TABLE eval_suite (
    eval_id text NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
    case_id text NOT NULL,
    name text NOT NULL,
    input jsonb NOT NULL,
    expected jsonb NOT NULL,
    recorded_tools jsonb,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (eval_id, case_id)
);

-- Pre-migration finished evals only include cases with actual results.
INSERT INTO eval_suite
SELECT e.id, c.id, c.name, c.input, c.expected, c.recorded_tools, c.created_at
FROM eval_runs e JOIN eval_cases c ON c.agent_id = e.agent_id
WHERE e.status IN ('queued','running')
   OR EXISTS (SELECT FROM eval_results r WHERE r.eval_id = e.id AND r.case_id = c.id)
   OR EXISTS (SELECT FROM runs r WHERE r.eval_id = e.id AND r.eval_case_id = c.id);

ALTER TABLE runs DROP CONSTRAINT runs_eval_case_id_fkey,
    DROP CONSTRAINT runs_eval_case_version_key,
    ADD COLUMN trial integer NOT NULL DEFAULT 1 CHECK (trial BETWEEN 1 AND 3),
    ADD FOREIGN KEY (eval_id, eval_case_id) REFERENCES eval_suite ON DELETE CASCADE,
    ADD UNIQUE (eval_id, eval_case_id, version_id, trial);

ALTER TABLE eval_results DROP CONSTRAINT eval_results_case_id_fkey,
    DROP CONSTRAINT eval_results_pkey,
    ADD COLUMN trial integer NOT NULL DEFAULT 1 CHECK (trial BETWEEN 1 AND 3),
    ADD COLUMN cache_key text,
    ADD COLUMN cached boolean NOT NULL DEFAULT false,
    ADD FOREIGN KEY (eval_id, case_id) REFERENCES eval_suite ON DELETE CASCADE,
    ADD PRIMARY KEY (eval_id, case_id, version_id, trial);

CREATE INDEX eval_trial_cache ON eval_results (cache_key)
    WHERE cache_key IS NOT NULL AND NOT cached;

CREATE FUNCTION suite_matches(eid text, aid text) RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT NOT EXISTS (
        SELECT FROM (SELECT * FROM eval_suite WHERE eval_id = eid) s
        FULL JOIN (SELECT * FROM eval_cases WHERE agent_id = aid) c ON c.id = s.case_id
        WHERE s.case_id IS NULL OR c.id IS NULL OR
            (s.name, s.input, s.expected, s.recorded_tools)
            IS DISTINCT FROM (c.name, c.input, c.expected, c.recorded_tools)
    )
$$;

CREATE FUNCTION protect_eval_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'evaluation snapshots are immutable' USING ERRCODE = 'check_violation';
END
$$;
CREATE TRIGGER immutable_eval_suite BEFORE UPDATE ON eval_suite
    FOR EACH ROW EXECUTE FUNCTION protect_eval_snapshot();
CREATE TRIGGER immutable_eval_policy BEFORE UPDATE OF trials, tolerance, use_cache ON eval_runs
    FOR EACH ROW EXECUTE FUNCTION protect_eval_snapshot();
