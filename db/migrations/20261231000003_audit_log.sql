-- migrate:up

CREATE TABLE audit.events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    -- Filled in by the trigger, so a caller cannot record an action under another name.
    db_user text NOT NULL,
    subject text NOT NULL,
    role text NOT NULL,
    action text NOT NULL CHECK (action ~ '^[a-z_]+(\.[a-z_]+)+$'),
    resource text CHECK (length(resource) <= 200),
    allowed boolean NOT NULL,
    trace_id text CHECK (trace_id ~ '^[0-9a-f]{32}$')
);
CREATE INDEX ON audit.events (occurred_at DESC);
CREATE INDEX ON audit.events (subject, occurred_at DESC);

CREATE FUNCTION audit.stamp() RETURNS trigger
LANGUAGE plpgsql SET search_path = ''
AS $$
BEGIN
    NEW.occurred_at := clock_timestamp();
    NEW.db_user := session_user;
    NEW.subject := COALESCE(app.subject(), 'anonymous');
    NEW.role := COALESCE(app.role(), 'none');
    RETURN NEW;
END $$;
CREATE TRIGGER stamp BEFORE INSERT ON audit.events FOR EACH ROW EXECUTE FUNCTION audit.stamp();

-- Grants already prevent changes. This also stops the owner, for example in a careless migration.
CREATE FUNCTION audit.refuse_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = ''
AS $$ BEGIN RAISE EXCEPTION 'audit events are append-only' USING ERRCODE = 'insufficient_privilege'; END $$;
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON audit.events
FOR EACH STATEMENT EXECUTE FUNCTION audit.refuse_change();

ALTER TABLE audit.events ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit.events FORCE ROW LEVEL SECURITY;
CREATE POLICY record ON audit.events FOR INSERT TO api_access, agents_access WITH CHECK (true);
CREATE POLICY auditors_read ON audit.events FOR SELECT TO api_access USING ((SELECT app.role()) = 'auditor');

GRANT INSERT (action, resource, allowed, trace_id) ON audit.events TO api_access, agents_access;
GRANT SELECT ON audit.events TO api_access;

-- migrate:down
DROP TABLE audit.events;
DROP FUNCTION audit.refuse_change();
DROP FUNCTION audit.stamp();
