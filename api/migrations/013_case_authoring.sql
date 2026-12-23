-- Cases at scale (Phase 8, W6): cases come from runs, imports or by hand, and can be
-- edited. `expected` holds either the legacy form ({"category", "must_call"?,
-- "must_not_call"?}) or JSON-path expectations ({"checks": [...], "must_call"?,
-- "must_not_call"?}, contract K5). One column for both, so suite_matches() and the eval
-- cache key already cover an edit: changing a case stales the gates that included it.

ALTER TABLE eval_cases
    ADD COLUMN source text NOT NULL DEFAULT 'manual'
        CHECK (source IN ('run', 'import', 'manual', 'seed')),
    ADD COLUMN updated_at timestamptz,
    ADD COLUMN updated_by text;

UPDATE eval_cases SET source = CASE WHEN source_run_id IS NULL THEN 'seed' ELSE 'run' END;
