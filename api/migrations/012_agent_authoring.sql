-- Authoring (Phase 8, W6): agents people create themselves, archive instead of delete,
-- a sample input and a release policy per agent, an output contract per version,
-- runs that try a saved version without serving traffic, and idempotent creation.

ALTER TABLE agents
    -- Archived agents keep their history but take no new runs, evals or versions.
    ADD COLUMN archived_at timestamptz,
    ADD COLUMN archived_by text,
    -- What the run form starts with: a string, or an object for structured input.
    ADD COLUMN sample_input jsonb
        CHECK (sample_input IS NULL OR jsonb_typeof(sample_input) IN ('string', 'object')),
    -- {"trials": 1|3|5, "tolerance": 0..0.5}. NULL: three trials, the server tolerance.
    ADD COLUMN release_policy jsonb
        CHECK (release_policy IS NULL OR jsonb_typeof(release_policy) = 'object'),
    -- The template the agent was created from (app/templates.py), if any.
    ADD COLUMN template text CHECK (template ~ '^[a-z0-9][a-z0-9-]{0,62}$');

ALTER TABLE agent_versions
    -- {"preset": "text"} or {"preset": "json", "schema": {...}}. NULL is the triage
    -- contract every version saved before output contracts has, so their hashes stand.
    ADD COLUMN output_schema jsonb
        CHECK (output_schema IS NULL OR jsonb_typeof(output_schema) = 'object'),
    -- The version a person started editing from ("Based on v3"). Not part of the hash.
    ADD COLUMN base_version_id text REFERENCES agent_versions (id) ON DELETE SET NULL;

-- A playground run tries a saved version that isn't live: it is not traffic, so live
-- metrics skip it.
ALTER TABLE runs
    ADD COLUMN playground boolean NOT NULL DEFAULT false,
    ADD COLUMN idempotency_key text CHECK (length(idempotency_key) BETWEEN 1 AND 200);

ALTER TABLE eval_runs
    ADD COLUMN idempotency_key text CHECK (length(idempotency_key) BETWEEN 1 AND 200);

-- The same key from the same person in the same project names one run (or eval).
CREATE UNIQUE INDEX runs_idempotency_idx ON runs (project_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE UNIQUE INDEX eval_runs_idempotency_idx
    ON eval_runs (project_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

-- Release policies may ask for one, three or five trials per case.
ALTER TABLE eval_runs DROP CONSTRAINT eval_runs_trials_check,
    ADD CONSTRAINT eval_runs_trials_check CHECK (trials IN (1, 3, 5));
ALTER TABLE runs DROP CONSTRAINT runs_trial_check,
    ADD CONSTRAINT runs_trial_check CHECK (trial BETWEEN 1 AND 5);
ALTER TABLE eval_results DROP CONSTRAINT eval_results_trial_check,
    ADD CONSTRAINT eval_results_trial_check CHECK (trial BETWEEN 1 AND 5);

-- Sample agents loaded before templates existed are the IT-triage templates.
UPDATE agents SET template = slug
WHERE template IS NULL AND slug IN ('it-triage', 'it-triage-conduit');

-- Agent lists hide archived agents; the runs list for an agent skips playground runs.
CREATE INDEX agents_project_active_idx ON agents (project_id, created_at)
    WHERE archived_at IS NULL;
