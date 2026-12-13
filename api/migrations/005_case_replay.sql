-- NULL is a seeded case with live tools. An empty object forbids all calls.
ALTER TABLE eval_cases ADD COLUMN recorded_tools jsonb
    CHECK (jsonb_typeof(recorded_tools) = 'object');

CREATE FUNCTION snapshot_tools(source_id text) RETURNS jsonb
LANGUAGE sql STABLE AS $$
    SELECT coalesce(jsonb_object_agg(step || ':' || call_index,
        jsonb_build_object('tool', tool, 'args', args, 'result', result, 'ok', ok)), '{}')
    FROM tool_executions WHERE run_id = source_id AND status = 'done'
$$;

UPDATE eval_cases SET recorded_tools = snapshot_tools(source_run_id)
WHERE source_run_id IS NOT NULL;
