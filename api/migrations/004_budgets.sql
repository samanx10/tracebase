-- An eval job lends its policy to every case run, including after a restart.
ALTER TABLE jobs
    ADD COLUMN is_demo boolean NOT NULL DEFAULT false,
    ADD COLUMN token_budget integer NOT NULL DEFAULT 32768 CHECK (token_budget > 0);

UPDATE jobs j SET is_demo = true
WHERE EXISTS (SELECT FROM runs r WHERE r.id = j.run_id AND r.project_id = 'demo')
   OR EXISTS (SELECT FROM eval_runs e WHERE e.id = j.eval_id AND e.project_id = 'demo');

CREATE TABLE demo_spend (
    day date PRIMARY KEY,
    committed_usd numeric(16, 6) NOT NULL CHECK (committed_usd >= 0)
);
