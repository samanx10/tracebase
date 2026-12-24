-- The gate's cost rule: a candidate whose mean cost per run rises past the allowed
-- increase is blocked. The limit is frozen into each eval like the tolerance.
-- The agent's release_policy may carry "max_cost_increase" (0..10, or null for no limit).

ALTER TABLE eval_runs
    -- 0.15 = +15%. NULL: cost was not limited (every eval from before this migration).
    ADD COLUMN max_cost_increase numeric(6, 4) CHECK (max_cost_increase BETWEEN 0 AND 10),
    -- Mean cost per trial run on each side. NULL: unknown (a model without a price).
    ADD COLUMN candidate_cost_usd numeric(12, 6) CHECK (candidate_cost_usd >= 0),
    ADD COLUMN baseline_cost_usd numeric(12, 6) CHECK (baseline_cost_usd >= 0);

DROP TRIGGER immutable_eval_policy ON eval_runs;
CREATE TRIGGER immutable_eval_policy
    BEFORE UPDATE OF trials, tolerance, use_cache, max_cost_increase ON eval_runs
    FOR EACH ROW EXECUTE FUNCTION protect_eval_snapshot();
