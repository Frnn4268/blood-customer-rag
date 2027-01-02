-- migrate:up

-- Documents that an editor sends. Claude will read them, so a second person has to approve the exact text.
CREATE TABLE kb.uploads (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL CHECK (name ~ '^[a-z0-9-]{1,80}$'),
    content text NOT NULL CHECK (octet_length(content) BETWEEN 1 AND 40000),
    state text NOT NULL DEFAULT 'inspecting' CHECK (
        state IN ('inspecting', 'refused', 'pending', 'rejected', 'approved', 'published', 'replaced', 'withdrawn')
    ),
    -- Filled in by the inspection. `problem` says why it was refused.
    title text,
    audience text CHECK (audience IN ('public', 'staff')),
    warnings text[] NOT NULL DEFAULT '{}',
    problem text,
    submitted_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    decided_by text,
    decided_at timestamptz,
    CONSTRAINT nobody_approves_their_own CHECK (decided_by <> submitted_by),
    CONSTRAINT approved_by_a_person CHECK (state NOT IN ('approved', 'published', 'replaced') OR decided_by IS NOT NULL)
);
CREATE INDEX ON kb.uploads (created_at DESC);
CREATE INDEX ON kb.uploads (state) WHERE state IN ('inspecting', 'approved');

-- Fills in who sent it and who decided, and allows only these steps.
CREATE FUNCTION kb.stamp_upload() RETURNS trigger
LANGUAGE plpgsql SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.submitted_by := app.subject();
    ELSIF (OLD.state, NEW.state) IN (('pending', 'approved'), ('pending', 'rejected')) THEN
        NEW.decided_by := app.subject();
        NEW.decided_at := clock_timestamp();
    ELSIF (OLD.state, NEW.state) NOT IN (
        ('inspecting', 'pending'), ('inspecting', 'refused'), ('approved', 'published'), ('approved', 'refused'),
        ('approved', 'withdrawn'), ('published', 'withdrawn'), ('published', 'replaced')
    ) THEN
        RAISE EXCEPTION 'a document cannot go from % to %', OLD.state, NEW.state
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER stamp BEFORE INSERT OR UPDATE ON kb.uploads FOR EACH ROW EXECUTE FUNCTION kb.stamp_upload();

ALTER TABLE kb.uploads ENABLE ROW LEVEL SECURITY;
ALTER TABLE kb.uploads FORCE ROW LEVEL SECURITY;

-- Editors send and decide. Nobody can change a text after it was sent.
GRANT USAGE ON SCHEMA kb TO api_access;
CREATE POLICY editors_read ON kb.uploads FOR SELECT TO api_access USING ((SELECT app.role()) = 'kb_editor');
CREATE POLICY editors_send ON kb.uploads FOR INSERT TO api_access
WITH CHECK ((SELECT app.role()) = 'kb_editor' AND state = 'inspecting');
-- The trigger says from which state.
CREATE POLICY editors_decide ON kb.uploads FOR UPDATE TO api_access
USING ((SELECT app.role()) = 'kb_editor')
WITH CHECK (state IN ('approved', 'rejected', 'withdrawn'));
GRANT SELECT, INSERT (name, content), UPDATE (state) ON kb.uploads TO api_access;

-- The inspection cannot approve. It publishes what a person approved.
CREATE POLICY ingest_read ON kb.uploads FOR SELECT TO ingest_access USING (true);
CREATE POLICY ingest_step ON kb.uploads FOR UPDATE TO ingest_access
USING (state IN ('inspecting', 'approved', 'published')) WITH CHECK (state IN ('pending', 'refused', 'published', 'replaced'));
GRANT SELECT, UPDATE (state, title, audience, warnings, problem) ON kb.uploads TO ingest_access;

ALTER TABLE kb.documents ADD COLUMN upload_id uuid UNIQUE REFERENCES kb.uploads;
CREATE POLICY ingest_publish ON kb.documents FOR INSERT TO ingest_access
WITH CHECK (
    origin = 'uploaded' AND state = 'published'
    AND EXISTS (
        SELECT 1 FROM kb.uploads AS u
        WHERE u.id = upload_id AND u.state = 'approved' AND u.name = documents.id AND u.audience = documents.audience
        AND u.submitted_by = documents.submitted_by AND u.decided_by = documents.reviewed_by
        AND encode(sha256(convert_to(u.content, 'UTF8')), 'hex') = documents.content_sha256
    )
);
CREATE POLICY ingest_replace_upload ON kb.documents FOR DELETE TO ingest_access
USING (upload_id IS NOT NULL AND id IN (SELECT name FROM kb.uploads WHERE state = 'approved'));
CREATE POLICY ingest_publish ON kb.chunks FOR INSERT TO ingest_access
WITH CHECK (
    document_id IN (
        SELECT d.id FROM kb.documents AS d INNER JOIN kb.uploads AS u ON u.id = d.upload_id WHERE u.state = 'approved'
    )
);

-- An editor takes a document back at once, without waiting for another service.
CREATE POLICY editors_see_uploads ON kb.documents FOR SELECT TO api_access
USING ((SELECT app.role()) = 'kb_editor' AND upload_id IS NOT NULL);
CREATE POLICY editors_withdraw ON kb.documents FOR DELETE TO api_access
USING ((SELECT app.role()) = 'kb_editor' AND upload_id IS NOT NULL);
GRANT SELECT (id, upload_id), DELETE ON kb.documents TO api_access;

-- migrate:down
REVOKE ALL ON kb.documents FROM api_access;
DROP POLICY editors_withdraw ON kb.documents;
DROP POLICY editors_see_uploads ON kb.documents;
DROP POLICY ingest_publish ON kb.chunks;
DROP POLICY ingest_replace_upload ON kb.documents;
DROP POLICY ingest_publish ON kb.documents;
-- Otherwise the policies would hide these rows from their owner, and nobody could withdraw them any more.
ALTER TABLE kb.documents NO FORCE ROW LEVEL SECURITY;
DELETE FROM kb.documents WHERE upload_id IS NOT NULL;
ALTER TABLE kb.documents FORCE ROW LEVEL SECURITY;
ALTER TABLE kb.documents DROP COLUMN upload_id;
DROP TABLE kb.uploads;
DROP FUNCTION kb.stamp_upload();
REVOKE USAGE ON SCHEMA kb FROM api_access;
