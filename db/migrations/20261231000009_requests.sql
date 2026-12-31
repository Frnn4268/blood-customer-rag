-- migrate:up

-- What a customer wants done to an order. The agents can only write it down. A person decides.
CREATE TABLE chat.requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    question_id uuid NOT NULL REFERENCES chat.questions ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('cancel_order', 'return_order')),
    order_id text NOT NULL REFERENCES app.orders,
    customer_id bigint NOT NULL REFERENCES app.customers,
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'approved', 'rejected')),
    requested_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    decided_by text,
    decided_at timestamptz,
    CONSTRAINT nobody_decides_their_own CHECK (decided_by <> requested_by),
    CONSTRAINT decided_has_a_person CHECK ((state = 'pending') = (decided_by IS NULL)),
    CONSTRAINT decided_has_a_time CHECK ((state = 'pending') = (decided_at IS NULL))
);
-- Asking twice does not create a second request.
CREATE UNIQUE INDEX ON chat.requests (order_id, kind) WHERE state = 'pending';
CREATE INDEX ON chat.requests (customer_id, created_at DESC);
CREATE INDEX ON chat.requests (question_id);

-- Fills in who asked and who decided, and refuses to change a decision.
CREATE FUNCTION chat.stamp_request() RETURNS trigger
LANGUAGE plpgsql SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.requested_by := app.subject();
    ELSIF OLD.state <> 'pending' THEN
        RAISE EXCEPTION 'this request was already decided' USING ERRCODE = 'object_not_in_prerequisite_state';
    ELSE
        NEW.decided_by := app.subject();
        NEW.decided_at := clock_timestamp();
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER stamp BEFORE INSERT OR UPDATE ON chat.requests FOR EACH ROW EXECUTE FUNCTION chat.stamp_request();

ALTER TABLE chat.requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat.requests FORCE ROW LEVEL SECURITY;

-- Row policies on orders apply here too, so the order must be one that the person who asked may see.
CREATE POLICY propose ON chat.requests FOR INSERT TO agents_access
WITH CHECK (
    state = 'pending'
    AND EXISTS (SELECT 1 FROM app.orders AS o WHERE o.id = order_id AND o.customer_id = requests.customer_id)
    AND EXISTS (
        SELECT 1 FROM chat.questions AS q WHERE q.id = question_id AND q.customer_id = requests.customer_id
        AND q.subject = (SELECT app.subject())
    )
);
CREATE POLICY own ON chat.requests FOR SELECT TO agents_access USING (requested_by = (SELECT app.subject()));
GRANT INSERT (question_id, kind, order_id, customer_id) ON chat.requests TO agents_access;
GRANT SELECT ON chat.requests TO agents_access;

CREATE POLICY through_customer ON chat.requests FOR SELECT TO api_access
USING (customer_id IN (SELECT id FROM app.customers));
CREATE POLICY decide ON chat.requests FOR UPDATE TO api_access
USING ((SELECT app.role()) = 'support' AND customer_id IN (SELECT id FROM app.customers))
WITH CHECK ((SELECT app.role()) = 'support' AND state IN ('approved', 'rejected'));
GRANT SELECT ON chat.requests TO api_access;
GRANT UPDATE (state) ON chat.requests TO api_access;

-- The only way to change an order. It needs an approved request, which needs a person.
CREATE POLICY cancel_when_approved ON app.orders FOR UPDATE TO api_access
USING (
    (SELECT app.role()) = 'support'
    AND id IN (SELECT order_id FROM chat.requests WHERE kind = 'cancel_order' AND state = 'approved')
)
WITH CHECK (cancelled);
GRANT UPDATE (cancelled) ON app.orders TO api_access;

-- Support staff read the question behind a request before they decide.
CREATE POLICY behind_a_request ON chat.questions FOR SELECT TO api_access
USING ((SELECT app.role()) = 'support' AND id IN (SELECT question_id FROM chat.requests));

-- Was the answer useful?
ALTER TABLE chat.questions ADD COLUMN helpful boolean;
CREATE POLICY rate ON chat.questions FOR UPDATE TO api_access
USING (subject = (SELECT app.subject()) AND role = (SELECT app.role()) AND state = 'answered')
WITH CHECK (true);
GRANT SELECT (helpful), UPDATE (helpful) ON chat.questions TO api_access;

-- migrate:down
DROP POLICY rate ON chat.questions;
ALTER TABLE chat.questions DROP COLUMN helpful;
DROP POLICY behind_a_request ON chat.questions;
REVOKE UPDATE (cancelled) ON app.orders FROM api_access;
DROP POLICY cancel_when_approved ON app.orders;
DROP TABLE chat.requests;
DROP FUNCTION chat.stamp_request();
