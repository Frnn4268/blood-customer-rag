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

-- Permissions belong to these roles, which cannot log in.
CREATE ROLE api_access NOLOGIN;
CREATE ROLE agents_access NOLOGIN;
CREATE ROLE ingest_access NOLOGIN;
-- Owns the reporting views, the only objects that may read every customer.
CREATE ROLE reporting_owner NOLOGIN;

-- Owns the tables. It is not a superuser and cannot manage roles, so row-level security still
-- applies to it.
CREATE ROLE migrator LOGIN NOSUPERUSER NOCREATEROLE NOBYPASSRLS PASSWORD :'migrator_password';
-- It may hand views over to reporting_owner, but does not inherit that role's access to customers.
GRANT reporting_owner TO migrator WITH INHERIT FALSE, SET TRUE;

-- One login per service, so a leaked credential reaches only what that service needs.
CREATE ROLE api LOGIN NOSUPERUSER NOBYPASSRLS CONNECTION LIMIT 80 PASSWORD :'api_password' IN ROLE api_access;
CREATE ROLE agents LOGIN NOSUPERUSER NOBYPASSRLS CONNECTION LIMIT 80 PASSWORD :'agents_password' IN ROLE agents_access;
CREATE ROLE ingest LOGIN NOSUPERUSER NOBYPASSRLS CONNECTION LIMIT 5 PASSWORD :'ingest_password' IN ROLE ingest_access;

-- These limits live here because PgBouncer does not pass on settings sent by a client. The API gives
-- up after 5 seconds, so PostgreSQL has to stop first.
ALTER ROLE api SET statement_timeout = '3s';
ALTER ROLE api SET idle_in_transaction_session_timeout = '5s';
ALTER ROLE api SET timezone = 'UTC';
ALTER ROLE agents SET statement_timeout = '10s';
ALTER ROLE agents SET idle_in_transaction_session_timeout = '10s';

CREATE DATABASE app OWNER migrator;
REVOKE ALL ON DATABASE app FROM PUBLIC;
GRANT CONNECT ON DATABASE app TO api, agents, ingest;
REVOKE CONNECT ON DATABASE postgres, template1 FROM PUBLIC;

\connect app
CREATE EXTENSION vector;
SQL
