#!/bin/bash
# Gives each login the password that is in its file now. Runs as the administrator before every upgrade, so the
# database always agrees with the secrets. Running it again with the same passwords changes nothing.
set -euo pipefail

# psql goes on with an empty password when a file is missing, and then nobody could sign in with that login.
for login in migrator api agents ingest reports; do
  [ -s "/run/secrets/db_${login}_password" ] || { echo "There is no password for $login." >&2; exit 1; }
done

psql --no-psqlrc --quiet --set ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<'SQL'
\set migrator_password `cat /run/secrets/db_migrator_password`
\set api_password `cat /run/secrets/db_api_password`
\set agents_password `cat /run/secrets/db_agents_password`
\set ingest_password `cat /run/secrets/db_ingest_password`
\set reports_password `cat /run/secrets/db_reports_password`

-- All of them or none.
BEGIN;
ALTER ROLE migrator PASSWORD :'migrator_password';
ALTER ROLE api PASSWORD :'api_password';
ALTER ROLE agents PASSWORD :'agents_password';
ALTER ROLE ingest PASSWORD :'ingest_password';
ALTER ROLE reports PASSWORD :'reports_password';
COMMIT;
SQL
