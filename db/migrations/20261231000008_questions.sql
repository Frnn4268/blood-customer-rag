-- migrate:up

-- Questions wait here until the agent service takes them, so it needs no open port.
CREATE SCHEMA chat;
GRANT USAGE ON SCHEMA chat TO api_access, agents_access;

CREATE TABLE chat.questions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    -- Who asked. Filled in by the trigger, never by the service.
    subject text NOT NULL,
    role text NOT NULL CHECK (role IN ('customer', 'support')),
    -- Whose orders the answer may use.
    customer_id bigint NOT NULL REFERENCES app.customers,
    question text NOT NULL CHECK (length(question) BETWEEN 1 AND 1000),
    trace_id text CHECK (trace_id ~ '^[0-9a-f]{32}$'),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'running', 'answered', 'abstained', 'failed')),
    answer text,
    citations jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(citations) = 'array'),
    -- For staff who investigate an answer. The API cannot read it.
    reason text,
    prompt_version text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    -- A service that stops halfway loses the question when this time passes.
    lease_until timestamptz,
    attempts integer NOT NULL DEFAULT 0,
    CONSTRAINT only_answers_have_text CHECK ((state = 'answered') = (answer IS NOT NULL)),
    CONSTRAINT finished_has_a_time CHECK ((state IN ('queued', 'running')) = (finished_at IS NULL))
);
CREATE INDEX ON chat.questions (created_at) WHERE state IN ('queued', 'running');
CREATE INDEX ON chat.questions (subject, created_at DESC);

CREATE FUNCTION chat.stamp() RETURNS trigger
LANGUAGE plpgsql SET search_path = ''
AS $$
BEGIN
    NEW.subject := app.subject();
    NEW.role := app.role();
    RETURN NEW;
END $$;
CREATE TRIGGER stamp BEFORE INSERT ON chat.questions FOR EACH ROW EXECUTE FUNCTION chat.stamp();

-- One row per call to Claude. It holds no text. The cost stays when the question is deleted.
CREATE TABLE chat.model_calls (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    question_id uuid REFERENCES chat.questions ON DELETE SET NULL,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    agent text NOT NULL,
    model text NOT NULL,
    input_tokens integer NOT NULL,
    output_tokens integer NOT NULL,
    cache_read_tokens integer NOT NULL,
    cache_write_tokens integer NOT NULL,
    cost_usd numeric(12, 6) NOT NULL,
    milliseconds integer NOT NULL,
    outcome text NOT NULL
);
CREATE INDEX ON chat.model_calls (occurred_at);
CREATE INDEX ON chat.model_calls (question_id);

-- The agent service writes here while it can answer. Without a recent row, the API refuses questions.
CREATE TABLE chat.workers (
    name text PRIMARY KEY,
    seen_at timestamptz NOT NULL
);

ALTER TABLE chat.questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat.questions FORCE ROW LEVEL SECURITY;
ALTER TABLE chat.model_calls ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat.model_calls FORCE ROW LEVEL SECURITY;
ALTER TABLE chat.workers ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat.workers FORCE ROW LEVEL SECURITY;

CREATE POLICY ask ON chat.questions FOR INSERT TO api_access
WITH CHECK (state = 'queued' AND customer_id IN (SELECT id FROM app.customers));
CREATE POLICY own ON chat.questions FOR SELECT TO api_access
USING (subject = (SELECT app.subject()) AND role = (SELECT app.role()));
GRANT INSERT (customer_id, question, trace_id) ON chat.questions TO api_access;
GRANT SELECT (id, customer_id, question, state, answer, citations, created_at, finished_at)
ON chat.questions TO api_access;
CREATE POLICY look ON chat.workers FOR SELECT TO api_access USING (true);
GRANT SELECT ON chat.workers TO api_access;

-- The agents see work that is waiting, their caller's own questions, and what is old enough to delete.
CREATE POLICY work ON chat.questions FOR SELECT TO agents_access
USING (
    state IN ('queued', 'running')
    OR subject = (SELECT app.subject())
    OR created_at < now() - interval '90 days'
);
CREATE POLICY finish ON chat.questions FOR UPDATE TO agents_access
USING (state IN ('queued', 'running')) WITH CHECK (true);
CREATE POLICY forget ON chat.questions FOR DELETE TO agents_access
USING (created_at < now() - interval '90 days');
GRANT SELECT, DELETE ON chat.questions TO agents_access;
GRANT UPDATE (state, answer, citations, reason, prompt_version, finished_at, lease_until, attempts)
ON chat.questions TO agents_access;

CREATE POLICY record ON chat.model_calls FOR INSERT TO agents_access WITH CHECK (true);
CREATE POLICY total ON chat.model_calls FOR SELECT TO agents_access USING (true);
GRANT INSERT (question_id, agent, model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
              cost_usd, milliseconds, outcome) ON chat.model_calls TO agents_access;
-- Enough to stop when the money for the day is spent.
GRANT SELECT (occurred_at, cost_usd) ON chat.model_calls TO agents_access;
CREATE POLICY report ON chat.workers TO agents_access USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON chat.workers TO agents_access;

-- migrate:down
DROP SCHEMA chat CASCADE;
