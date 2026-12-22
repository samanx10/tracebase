-- BYOK: model keys users bring, an optional per-project daily spend cap, and which
-- provider and key scope each run used. See docs/adr/003-provider-neutral-byok.md.

-- One key per (project, provider, scope, owner). Workspace keys have no owner;
-- personal keys belong to one user. The key is sealed by the API (AES-256-GCM under
-- TRACEBASE_SECRETS_KEY, additional data project|provider|scope|owner); only its
-- last four characters are kept readable.
CREATE TABLE project_model_keys (
    project_id  text NOT NULL,
    provider    text NOT NULL CHECK (provider IN ('anthropic', 'openai', 'gemini')),
    scope       text NOT NULL CHECK (scope IN ('workspace', 'personal')),
    owner       text,
    sealed_key  bytea NOT NULL CHECK (length(sealed_key) > 28),
    last4       text NOT NULL CHECK (length(last4) <= 4),
    -- OpenAI-compatible endpoints only (OpenRouter, Groq, Ollama, ...).
    base_url    text CHECK (base_url IS NULL OR provider = 'openai'),
    created_by  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_by  text NOT NULL,
    -- The runtime rebuilds its client when this changes: rotation applies next turn.
    updated_at  timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK ((scope = 'personal') = (owner IS NOT NULL)),
    UNIQUE NULLS NOT DISTINCT (project_id, provider, scope, owner)
);

-- Per-project settings the workspace controls. A NULL cap means no cap.
CREATE TABLE project_settings (
    project_id          text PRIMARY KEY,
    daily_spend_cap_usd numeric(12, 2) CHECK (daily_spend_cap_usd > 0),
    updated_by          text NOT NULL,
    updated_at          timestamptz NOT NULL DEFAULT now()
);

-- Spend on paid model turns (BYOK or server-funded), per project and UTC day. Calls
-- whose cost is unknown (no price in prices.toml) are counted, not priced.
CREATE TABLE project_spend (
    project_id         text NOT NULL,
    day                date NOT NULL,
    known_usd          numeric(16, 6) NOT NULL DEFAULT 0 CHECK (known_usd >= 0),
    unknown_cost_calls integer NOT NULL DEFAULT 0 CHECK (unknown_cost_calls >= 0),
    PRIMARY KEY (project_id, day)
);

-- What actually ran. Never the key: only where it came from.
ALTER TABLE runs
    ADD COLUMN provider  text,
    ADD COLUMN key_scope text CHECK (key_scope IN ('workspace', 'personal', 'server'));

COMMENT ON TABLE demo_spend IS
    'Shared daily reservation for server-funded (Vertex AI) calls only. BYOK calls never use it.';
