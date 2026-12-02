-- The release loop: saved cases, evals of a candidate version against the live one,
-- the gate's verdict, and every move of the live pointer.
--
-- Day 3 stubs (labelled in the code): one scorer (category_match), a mean-vs-mean
-- gate, evals run in-process. Day 6 adds scorers, trials and the real gate.

-- A regression case: a ticket and what a correct answer must say about it.
CREATE TABLE eval_cases (
    id            text PRIMARY KEY,
    project_id    text NOT NULL,
    agent_id      text NOT NULL REFERENCES agents (id) ON DELETE CASCADE,
    name          text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    input         jsonb NOT NULL,
    -- Day 3: {"category": "..."}. Day 6 adds must_call / must_not_call.
    expected      jsonb NOT NULL,
    -- The run it was saved from, if any. A run becomes a case at most once.
    source_run_id text REFERENCES runs (id) ON DELETE SET NULL,
    created_by    text NOT NULL,
    -- clock_timestamp, not now(): cases seeded in one transaction keep their order.
    created_at    timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (agent_id, source_run_id)
);

CREATE INDEX eval_cases_agent_idx ON eval_cases (agent_id, created_at);

-- One eval: every case on the candidate and on the baseline (the live version when it started).
CREATE TABLE eval_runs (
    id                   text PRIMARY KEY,
    project_id           text NOT NULL,
    agent_id             text NOT NULL REFERENCES agents (id) ON DELETE CASCADE,
    candidate_version_id text NOT NULL REFERENCES agent_versions (id) ON DELETE CASCADE,
    baseline_version_id  text NOT NULL REFERENCES agent_versions (id) ON DELETE CASCADE,
    status               text NOT NULL DEFAULT 'queued'
                         CHECK (status IN ('queued', 'running', 'done', 'error')),
    -- The gate's answer, set when status = 'done'.
    verdict              text CHECK (verdict IN ('pass', 'fail')),
    -- Ordered, human-readable: why the gate decided what it did.
    reasons              jsonb NOT NULL DEFAULT '[]'::jsonb,
    case_count           integer NOT NULL DEFAULT 0 CHECK (case_count >= 0),
    candidate_score      numeric(5, 4) CHECK (candidate_score BETWEEN 0 AND 1),
    baseline_score       numeric(5, 4) CHECK (baseline_score BETWEEN 0 AND 1),
    error_message        text,
    created_by           text NOT NULL,
    created_at           timestamptz NOT NULL DEFAULT now(),
    finished_at          timestamptz,
    CHECK (candidate_version_id <> baseline_version_id),
    CHECK ((status = 'done') = (verdict IS NOT NULL)),
    CHECK (status NOT IN ('done', 'error') OR finished_at IS NOT NULL)
);

CREATE INDEX eval_runs_agent_idx ON eval_runs (agent_id, created_at DESC);
CREATE INDEX eval_runs_created_by_idx ON eval_runs (created_by);

-- A run made by an eval is not traffic: lists, metrics and the demo cap skip it.
ALTER TABLE runs ADD COLUMN eval_id text REFERENCES eval_runs (id) ON DELETE CASCADE;
CREATE INDEX runs_eval_idx ON runs (eval_id) WHERE eval_id IS NOT NULL;

-- One score per (eval, case, version).
CREATE TABLE eval_results (
    eval_id    text NOT NULL REFERENCES eval_runs (id) ON DELETE CASCADE,
    case_id    text NOT NULL REFERENCES eval_cases (id) ON DELETE CASCADE,
    version_id text NOT NULL REFERENCES agent_versions (id) ON DELETE CASCADE,
    run_id     text NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
    scorer     text NOT NULL,
    score      numeric(5, 4) NOT NULL CHECK (score BETWEEN 0 AND 1),
    -- What the scorer saw, so a FAIL can be explained without opening the run.
    detail     jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (eval_id, case_id, version_id)
);

-- Append-only history of the live pointer. Rollback walks it backwards.
CREATE TABLE promotions (
    id              text PRIMARY KEY,
    agent_id        text NOT NULL REFERENCES agents (id) ON DELETE CASCADE,
    kind            text NOT NULL CHECK (kind IN ('promote', 'rollback')),
    from_version_id text NOT NULL REFERENCES agent_versions (id) ON DELETE CASCADE,
    to_version_id   text NOT NULL REFERENCES agent_versions (id) ON DELETE CASCADE,
    -- The passing eval that allowed a promotion. Rollbacks need none.
    eval_id         text REFERENCES eval_runs (id) ON DELETE SET NULL,
    created_by      text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (kind = 'rollback' OR eval_id IS NOT NULL)
);

CREATE INDEX promotions_agent_idx ON promotions (agent_id, created_at DESC);
