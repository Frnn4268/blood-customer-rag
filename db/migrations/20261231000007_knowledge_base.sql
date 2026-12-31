-- migrate:up

-- The vector type lives in `public`. The bootstrap script installs it, because only the
-- administrator can.
CREATE SCHEMA kb;
GRANT USAGE ON SCHEMA kb, public TO agents_access, ingest_access;

CREATE TABLE kb.documents (
    id text PRIMARY KEY CHECK (id ~ '^[a-z0-9-]{1,80}$'),
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
    -- Staff documents are never shown to customers. An unmarked document counts as one.
    audience text NOT NULL DEFAULT 'staff' CHECK (audience IN ('public', 'staff')),
    -- `bundled` documents were reviewed in this repository. `uploaded` ones need a reviewer.
    origin text NOT NULL CHECK (origin IN ('bundled', 'uploaded')),
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'published', 'rejected')),
    submitted_by text NOT NULL,
    reviewed_by text,
    -- What the automatic inspection noticed, for the reviewer.
    warnings text[] NOT NULL DEFAULT '{}',
    content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    -- Vectors from different models cannot be compared.
    embedding_model text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,
    CONSTRAINT nobody_reviews_their_own CHECK (reviewed_by <> submitted_by),
    CONSTRAINT uploads_need_a_reviewer CHECK (origin = 'bundled' OR state = 'pending' OR reviewed_by IS NOT NULL)
);

-- There is no vector index. Comparing every row is exact, and fast enough below about 50,000 rows.
CREATE TABLE kb.chunks (
    id text PRIMARY KEY,
    document_id text NOT NULL REFERENCES kb.documents ON DELETE CASCADE,
    position integer NOT NULL CHECK (position >= 0),
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 400),
    content text NOT NULL CHECK (length(content) BETWEEN 1 AND 4000),
    embedding vector(384) NOT NULL,
    UNIQUE (document_id, position)
);

ALTER TABLE kb.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE kb.documents FORCE ROW LEVEL SECURITY;
ALTER TABLE kb.chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE kb.chunks FORCE ROW LEVEL SECURITY;

CREATE POLICY published ON kb.documents FOR SELECT TO agents_access
USING (
    state = 'published'
    AND (expires_at IS NULL OR expires_at > now())
    AND (
        (audience = 'public' AND (SELECT app.role()) IN ('customer', 'support', 'analyst', 'kb_editor'))
        OR (audience = 'staff' AND (SELECT app.role()) IN ('support', 'kb_editor'))
    )
);
CREATE POLICY through_document ON kb.chunks FOR SELECT TO agents_access
USING (document_id IN (SELECT id FROM kb.documents));
GRANT SELECT ON kb.documents, kb.chunks TO agents_access;

-- Ingestion replaces bundled documents. It cannot publish an upload or touch one that is stored.
CREATE POLICY ingest_read ON kb.documents FOR SELECT TO ingest_access USING (true);
CREATE POLICY ingest_add ON kb.documents FOR INSERT TO ingest_access
WITH CHECK (origin = 'bundled' OR (state = 'pending' AND reviewed_by IS NULL));
CREATE POLICY ingest_replace ON kb.documents FOR DELETE TO ingest_access USING (origin = 'bundled');
CREATE POLICY ingest_read ON kb.chunks FOR SELECT TO ingest_access USING (true);
CREATE POLICY ingest_add ON kb.chunks FOR INSERT TO ingest_access
WITH CHECK (document_id IN (SELECT id FROM kb.documents WHERE origin = 'bundled' OR state = 'pending'));
GRANT SELECT, INSERT, DELETE ON kb.documents TO ingest_access;
GRANT SELECT, INSERT ON kb.chunks TO ingest_access;

-- migrate:down
DROP SCHEMA kb CASCADE;
REVOKE USAGE ON SCHEMA public FROM agents_access, ingest_access;
