-- migrate:up

-- Roles are created once by db/bootstrap.sh, so migrations need no power over roles.

REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

CREATE SCHEMA app;
CREATE SCHEMA audit;
GRANT USAGE ON SCHEMA app TO api_access, agents_access, ingest_access;
GRANT USAGE ON SCHEMA audit TO api_access, agents_access;

-- Who is asking. The services set these for one transaction, from the verified token:
--   app.subject      token subject
--   app.role         one of the roles in docs/PLAN.md, section 4
--   app.customer_id  only for customers
-- A missing value becomes NULL, which matches no row.
CREATE FUNCTION app.subject() RETURNS text
LANGUAGE sql STABLE PARALLEL SAFE SET search_path = ''
AS $$ SELECT NULLIF(current_setting('app.subject', true), '') $$;

CREATE FUNCTION app.role() RETURNS text
LANGUAGE sql STABLE PARALLEL SAFE SET search_path = ''
AS $$ SELECT NULLIF(current_setting('app.role', true), '') $$;

CREATE FUNCTION app.customer_id() RETURNS bigint
LANGUAGE sql STABLE PARALLEL SAFE SET search_path = ''
AS $$ SELECT NULLIF(current_setting('app.customer_id', true), '')::bigint $$;

GRANT EXECUTE ON FUNCTION app.subject(), app.role(), app.customer_id() TO api_access, agents_access, ingest_access;

-- migrate:down
DROP SCHEMA audit CASCADE;
DROP SCHEMA app CASCADE;
