-- Conduit integration (Phase 5): a per-project connection, Conduit tool specs frozen
-- into versions, and approvals that Conduit decides (Tracebase only polls them).

CREATE TABLE conduit_connections (
    project_id text PRIMARY KEY,
    url text NOT NULL,
    -- Where people approve and read the audit log; links only, never called.
    web_url text,
    client_id text NOT NULL,
    -- AES-256-GCM nonce||ciphertext, AAD "<project>|conduit|connection" (app/keys.py).
    sealed_secret bytea NOT NULL,
    last4 text NOT NULL,
    created_by text NOT NULL,
    updated_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

-- Conduit tools a version uses, as they were when it was saved:
-- {"conduit.search_documents": {"description", "parameters", "risk"}}.
-- Versions stay immutable and replayable without a live connection.
ALTER TABLE agent_versions ADD COLUMN tool_specs jsonb NOT NULL DEFAULT '{}';

ALTER TABLE approvals
    ADD COLUMN source text NOT NULL DEFAULT 'tracebase'
        CHECK (source IN ('tracebase', 'conduit')),
    ADD COLUMN external_call_id text,
    ADD COLUMN audit_id bigint,
    ADD COLUMN next_poll_at timestamptz,
    ADD COLUMN poll_interval_s integer CHECK (poll_interval_s > 0),
    -- Conduit said approved but has not run the call yet; stuck after about a minute.
    ADD COLUMN approved_unexecuted_since timestamptz,
    ADD CHECK ((source = 'conduit') = (external_call_id IS NOT NULL));

CREATE INDEX approvals_conduit_poll_idx ON approvals (next_poll_at)
    WHERE decision = 'pending' AND source = 'conduit';
