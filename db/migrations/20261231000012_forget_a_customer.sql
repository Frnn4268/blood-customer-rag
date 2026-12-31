-- migrate:up

-- Deletes what identifies a customer, when that person asks for it. Orders stay, because accounting needs them,
-- but nothing says whose they were. Only the login of the migrations can call it, so no service can.
GRANT USAGE ON SCHEMA app, chat, audit TO forget_owner;
GRANT EXECUTE ON FUNCTION app.subject(), app.role() TO forget_owner;
GRANT SELECT (id), UPDATE (full_name, email) ON app.customers TO forget_owner;
GRANT SELECT (customer_id), DELETE ON app.support_assignments, chat.questions TO forget_owner;
GRANT INSERT (action, resource, allowed) ON audit.events TO forget_owner;
CREATE POLICY forget ON app.customers TO forget_owner USING (true) WITH CHECK (true);
CREATE POLICY forget ON app.support_assignments TO forget_owner USING (true);
CREATE POLICY forget_customer ON chat.questions TO forget_owner USING (true);
CREATE POLICY forget ON audit.events FOR INSERT TO forget_owner WITH CHECK (action = 'customers.forget');

CREATE FUNCTION app.forget_customer(customer bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
    IF app.subject() IS NULL THEN
        RAISE EXCEPTION 'set app.subject to your name first, for the audit log';
    END IF;
    UPDATE app.customers SET full_name = 'Deleted customer', email = 'deleted-' || id || '@example.invalid'
    WHERE id = customer;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'customer % does not exist', customer;
    END IF;
    -- Their answers and requests go with the questions. The cost stays, without saying whose it was.
    DELETE FROM chat.questions WHERE customer_id = customer;
    DELETE FROM app.support_assignments WHERE customer_id = customer;
    INSERT INTO audit.events (action, resource, allowed) VALUES ('customers.forget', 'customers/' || customer, true);
END $$;
REVOKE EXECUTE ON FUNCTION app.forget_customer(bigint) FROM PUBLIC;
GRANT CREATE ON SCHEMA app TO forget_owner;
ALTER FUNCTION app.forget_customer(bigint) OWNER TO forget_owner;
REVOKE CREATE ON SCHEMA app FROM forget_owner;
-- Only the owner of a function can share it.
SET LOCAL ROLE forget_owner;
GRANT EXECUTE ON FUNCTION app.forget_customer(bigint) TO migrator;
RESET ROLE;

-- migrate:down
DROP FUNCTION app.forget_customer(bigint);
DROP POLICY forget ON audit.events;
DROP POLICY forget_customer ON chat.questions;
DROP POLICY forget ON app.support_assignments;
DROP POLICY forget ON app.customers;
REVOKE ALL ON audit.events, chat.questions, app.support_assignments, app.customers FROM forget_owner;
REVOKE ALL ON FUNCTION app.subject(), app.role() FROM forget_owner;
REVOKE ALL ON SCHEMA app, chat, audit FROM forget_owner;
