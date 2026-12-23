-- Who may move the live pointer, and an append-only record of workspace settings changes.
-- (Phase 8 plan numbers shifted: 016 is this file, API tokens take 017.)

-- Off by default: only admins and the owner promote and roll back. When on, members can too.
ALTER TABLE project_settings
    ADD COLUMN members_may_promote boolean NOT NULL DEFAULT false;

-- One row per change to workspace settings (model keys, spend cap, Conduit connection,
-- release access, ...). Written in the same transaction as the change it records.
-- Never holds a secret: keys appear by provider, scope and last four characters only.
CREATE TABLE settings_events (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id  text NOT NULL,
    actor       text NOT NULL,
    actor_role  text NOT NULL CHECK (actor_role IN ('demo', 'member', 'admin', 'owner', 'service')),
    -- Dotted lowercase, area first: model_key.set, spend_cap.set, conduit.delete, ...
    action      text NOT NULL CHECK (action ~ '^[a-z][a-z_]*(\.[a-z][a-z_]*)+$' AND length(action) <= 64),
    target      text CHECK (length(target) <= 200),
    detail      jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(detail) = 'object'),
    created_at  timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX settings_events_by_project ON settings_events (project_id, id DESC);

CREATE FUNCTION settings_events_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'settings_events is append-only' USING ERRCODE = 'insufficient_privilege';
END;
$$;

CREATE TRIGGER settings_events_no_update BEFORE UPDATE OR DELETE ON settings_events
    FOR EACH ROW EXECUTE FUNCTION settings_events_append_only();
CREATE TRIGGER settings_events_no_truncate BEFORE TRUNCATE ON settings_events
    FOR EACH STATEMENT EXECUTE FUNCTION settings_events_append_only();
