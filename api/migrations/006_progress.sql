-- Notify only after commit. Clients re-read project-scoped state, never row contents.
CREATE FUNCTION notify_progress() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_TABLE_NAME = 'spans' THEN
        PERFORM pg_notify('tracebase_progress', NEW.run_id);
    ELSIF TG_TABLE_NAME = 'eval_results' THEN
        PERFORM pg_notify('tracebase_progress', NEW.eval_id);
    ELSE
        PERFORM pg_notify('tracebase_progress', NEW.id);
    END IF;
    RETURN NULL;
END
$$;

CREATE TRIGGER run_progress AFTER UPDATE OF status ON runs
    FOR EACH ROW EXECUTE FUNCTION notify_progress();
CREATE TRIGGER span_progress AFTER INSERT OR UPDATE OF status ON spans
    FOR EACH ROW EXECUTE FUNCTION notify_progress();
CREATE TRIGGER eval_progress AFTER UPDATE OF status ON eval_runs
    FOR EACH ROW EXECUTE FUNCTION notify_progress();
CREATE TRIGGER score_progress AFTER INSERT ON eval_results
    FOR EACH ROW EXECUTE FUNCTION notify_progress();
