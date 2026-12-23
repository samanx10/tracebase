-- Conduit link (Phase 8, W9): one Conduit agent per Tracebase agent when wanted,
-- connection health, withdrawn holds, faster polling while someone watches a run,
-- and Conduit's own words for its outcomes.

-- A connection row with agent_id NULL is the workspace's. A row with an agent_id is
-- that agent's own Conduit identity and is used instead (least privilege per agent).
ALTER TABLE conduit_connections DROP CONSTRAINT conduit_connections_pkey;
ALTER TABLE conduit_connections
    ADD COLUMN agent_id text REFERENCES agents (id) ON DELETE CASCADE,
    ADD CONSTRAINT conduit_connections_scope_key UNIQUE NULLS NOT DISTINCT (project_id, agent_id),
    -- Health, kept honest by Test, Save and by calls that runs make: when the
    -- credentials last worked, when they were last tried, and what went wrong.
    ADD COLUMN last_checked_at timestamptz,
    ADD COLUMN last_ok_at timestamptz,
    ADD COLUMN last_error_code text,
    ADD COLUMN last_error text,
    ADD CHECK ((last_error_code IS NULL) = (last_error IS NULL));

-- Withdrawing a hold in Conduit after its run was cancelled here. NULL: nothing to
-- withdraw. pending: still to be confirmed by Conduit (the poller retries).
-- done: Conduit says the call can no longer run. failed: it could not be withdrawn
-- (already approved, or Conduit never answered); withdraw_error says which.
ALTER TABLE approvals
    ADD COLUMN withdraw_state text CHECK (withdraw_state IN ('pending', 'done', 'failed')),
    ADD COLUMN withdraw_error text,
    ADD COLUMN withdraw_attempts integer NOT NULL DEFAULT 0 CHECK (withdraw_attempts >= 0),
    ADD COLUMN next_withdraw_at timestamptz,
    -- Someone has the run page open: poll at least every 15 s until then.
    ADD COLUMN watched_until timestamptz,
    ADD COLUMN last_polled_at timestamptz,
    ADD CHECK (withdraw_state IS NULL OR source = 'conduit');

-- Conduit says rejected, not denied; a hold can also be withdrawn in Conduit, or left
-- behind when the workspace disconnects Conduit.
ALTER TABLE approvals DROP CONSTRAINT approvals_decision_check,
    ADD CONSTRAINT approvals_decision_check CHECK (decision IN (
        'pending', 'approved', 'denied', 'rejected', 'cancelled', 'expired', 'withdrawn',
        'disconnected'));
UPDATE approvals SET decision = 'rejected' WHERE source = 'conduit' AND decision = 'denied';

-- Holds cancelled before this migration may still be pending in Conduit: withdraw them.
UPDATE approvals SET withdraw_state = 'pending', next_withdraw_at = now()
WHERE source = 'conduit' AND decision = 'cancelled' AND expires_at > now();

CREATE INDEX approvals_withdraw_idx ON approvals (next_withdraw_at)
    WHERE withdraw_state = 'pending';
