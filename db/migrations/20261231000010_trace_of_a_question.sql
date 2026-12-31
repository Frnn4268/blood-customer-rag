-- migrate:up

-- With the trace, this lets the agents continue the trace of the request that asked.
ALTER TABLE chat.questions ADD COLUMN span_id text CHECK (span_id ~ '^[0-9a-f]{16}$');
GRANT INSERT (span_id) ON chat.questions TO api_access;

-- migrate:down
ALTER TABLE chat.questions DROP COLUMN span_id;
