#!/bin/bash
# Creates the roles and the database. Runs once, as the PostgreSQL administrator, when the data
# directory is empty. Passwords come from files so they never appear in Git, in the environment or
# in the process list.
set -euo pipefail

psql --no-psqlrc --set ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<'SQL'
\set migrator_password `cat /run/secrets/db_migrator_password`
\set api_password `cat /run/secrets/db_api_password`
\set agents_password `cat /run/secrets/db_agents_password`
\set ingest_password `cat /run/secrets/db_ingest_password`
\set reports_password `cat /run/secrets/db_reports_password`

-- The administrator of Amazon RDS is no superuser, and may only give a database to a role that it can become.
SET createrole_self_grant = 'set';

-- Permissions belong to these roles, which cannot log in.
CREATE ROLE api_access NOLOGIN;
CREATE ROLE agents_access NOLOGIN;
CREATE ROLE ingest_access NOLOGIN;
CREATE ROLE reports_access NOLOGIN;
-- Owns the reporting views, the only objects that may read every customer.
CREATE ROLE reporting_owner NOLOGIN;
-- Owns the function that deletes the data of a customer who asks for it.
CREATE ROLE forget_owner NOLOGIN;

-- Owns the tables. It is not a superuser and cannot manage roles, so row-level security still
-- applies to it.
CREATE ROLE migrator LOGIN NOSUPERUSER NOCREATEROLE NOBYPASSRLS PASSWORD :'migrator_password';
-- It may hand views and that function over to these two, but does not inherit their access to customers.
GRANT reporting_owner, forget_owner TO migrator WITH INHERIT FALSE, SET TRUE;

-- One login per service, so a leaked credential reaches only what that service needs.
CREATE ROLE api LOGIN NOSUPERUSER NOBYPASSRLS CONNECTION LIMIT 80 PASSWORD :'api_password' IN ROLE api_access;
CREATE ROLE agents LOGIN NOSUPERUSER NOBYPASSRLS CONNECTION LIMIT 80 PASSWORD :'agents_password' IN ROLE agents_access;
CREATE ROLE ingest LOGIN NOSUPERUSER NOBYPASSRLS CONNECTION LIMIT 5 PASSWORD :'ingest_password' IN ROLE ingest_access;
CREATE ROLE reports LOGIN NOSUPERUSER NOBYPASSRLS CONNECTION LIMIT 10 PASSWORD :'reports_password' IN ROLE reports_access;

-- These limits live here because PgBouncer does not pass on settings sent by a client. The API gives
-- up after 5 seconds, so PostgreSQL has to stop first.
ALTER ROLE api SET statement_timeout = '3s';
ALTER ROLE api SET idle_in_transaction_session_timeout = '5s';
ALTER ROLE api SET timezone = 'UTC';
ALTER ROLE agents SET statement_timeout = '10s';
ALTER ROLE agents SET idle_in_transaction_session_timeout = '10s';
-- What this login may see is set by its permissions.
ALTER ROLE reports SET default_transaction_read_only = on;
ALTER ROLE reports SET statement_timeout = '30s';

CREATE DATABASE app OWNER migrator;
REVOKE ALL ON DATABASE app FROM PUBLIC;
GRANT CONNECT ON DATABASE app TO api, agents, ingest, reports;
REVOKE CONNECT ON DATABASE postgres, template1 FROM PUBLIC;

\connect app
CREATE EXTENSION IF NOT EXISTS vector;
SQL
