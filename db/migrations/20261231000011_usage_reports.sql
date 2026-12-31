-- migrate:up

-- What the agents used and cost. reporting_owner cannot read who asked, the questions or the answers.
GRANT USAGE ON SCHEMA chat TO reporting_owner;
GRANT SELECT (id, customer_id, state, reason, created_at) ON chat.questions TO reporting_owner;
GRANT SELECT ON chat.model_calls TO reporting_owner;
CREATE POLICY reporting ON chat.questions FOR SELECT TO reporting_owner USING (true);
CREATE POLICY reporting ON chat.model_calls FOR SELECT TO reporting_owner USING (true);

CREATE VIEW reporting.usage_by_day WITH (security_barrier) AS
SELECT
    (occurred_at AT TIME ZONE 'UTC')::date AS day,
    agent,
    model,
    count(*) AS calls,
    count(*) FILTER (WHERE outcome <> 'end_turn') AS failed_calls,
    sum(input_tokens) AS input_tokens,
    sum(output_tokens) AS output_tokens,
    sum(cache_read_tokens) AS cache_read_tokens,
    sum(cache_write_tokens) AS cache_write_tokens,
    sum(cost_usd) AS cost_usd
FROM chat.model_calls
WHERE (SELECT app.role()) IN ('analyst', 'auditor', 'admin')
GROUP BY 1, 2, 3;

CREATE VIEW reporting.questions_by_day WITH (security_barrier) AS
SELECT
    (created_at AT TIME ZONE 'UTC')::date AS day,
    state,
    -- What follows the colon can be the words of a judge about the answer.
    split_part(reason, ':', 1) AS reason,
    count(*) AS questions
FROM chat.questions
WHERE (SELECT app.role()) IN ('analyst', 'auditor', 'admin')
GROUP BY 1, 2, 3;

-- To find who costs too much. It names customers by number, so the API cannot read it.
CREATE VIEW reporting.cost_by_customer WITH (security_barrier) AS
SELECT
    q.customer_id,
    count(DISTINCT q.id) AS questions,
    sum(c.cost_usd) AS cost_usd
FROM chat.questions AS q
INNER JOIN chat.model_calls AS c ON q.id = c.question_id
GROUP BY q.customer_id;

GRANT CREATE, USAGE ON SCHEMA reporting TO reporting_owner;
ALTER VIEW reporting.usage_by_day OWNER TO reporting_owner;
ALTER VIEW reporting.questions_by_day OWNER TO reporting_owner;
ALTER VIEW reporting.cost_by_customer OWNER TO reporting_owner;
REVOKE CREATE ON SCHEMA reporting FROM reporting_owner;

GRANT USAGE ON SCHEMA reporting TO reports_access;
-- PostgreSQL checks the functions of a view with the rights of who reads it.
GRANT EXECUTE ON FUNCTION app.role() TO reports_access;
-- Only the owner of a view can share it.
SET LOCAL ROLE reporting_owner;
GRANT SELECT ON reporting.usage_by_day TO api_access;
GRANT SELECT ON reporting.sales_by_country, reporting.usage_by_day, reporting.questions_by_day,
reporting.cost_by_customer TO reports_access;
RESET ROLE;

-- migrate:down
SET LOCAL ROLE reporting_owner;
DROP VIEW reporting.cost_by_customer;
DROP VIEW reporting.questions_by_day;
DROP VIEW reporting.usage_by_day;
REVOKE SELECT ON reporting.sales_by_country FROM reports_access;
RESET ROLE;
REVOKE EXECUTE ON FUNCTION app.role() FROM reports_access;
REVOKE USAGE ON SCHEMA reporting FROM reports_access, reporting_owner;
DROP POLICY reporting ON chat.model_calls;
DROP POLICY reporting ON chat.questions;
REVOKE SELECT ON chat.model_calls FROM reporting_owner;
REVOKE SELECT (id, customer_id, state, reason, created_at) ON chat.questions FROM reporting_owner;
REVOKE USAGE ON SCHEMA chat FROM reporting_owner;
