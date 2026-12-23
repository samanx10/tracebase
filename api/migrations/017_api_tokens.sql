-- Project API tokens for CI and backend callers: tbk_<id>_<secret>.
-- Only a SHA-256 of the secret is stored; the token is shown once, at creation.
-- (Phase 8 plan numbers shifted: settings_events took 016, so tokens are 017.)

CREATE TABLE api_tokens (
    -- The public half of the token (tbk_<id>_...): 16 lowercase hex characters.
    id            text PRIMARY KEY CHECK (id ~ '^[0-9a-f]{16}$'),
    project_id    text NOT NULL,
    name          text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 80),
    scopes        text[] NOT NULL CHECK (
                      cardinality(scopes) BETWEEN 1 AND 4
                      AND scopes <@ ARRAY['read', 'runs:write', 'evals:write', 'admin']::text[]
                  ),
    secret_sha256 bytea NOT NULL CHECK (length(secret_sha256) = 32),
    created_by    text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    -- NULL: never expires (the UI defaults to 90 days).
    expires_at    timestamptz CHECK (expires_at IS NULL OR expires_at > created_at),
    -- Updated at most once a minute per token.
    last_used_at  timestamptz,
    revoked_at    timestamptz,
    revoked_by    text,
    CHECK ((revoked_at IS NULL) = (revoked_by IS NULL))
);

CREATE INDEX api_tokens_by_project ON api_tokens (project_id, created_at DESC);
