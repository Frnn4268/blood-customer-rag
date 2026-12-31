#!/usr/bin/env bash
# Creates throwaway credentials for the local environment. Existing files are kept, because the
# database volume was created with them. Real secrets never go here: see SECURITY.md.
set -euo pipefail

folder="${1:-$(dirname "$0")/../.local/credentials}"
mkdir -p "$folder"
# Containers run as other users and must read the files, so the folder is what keeps others out.
chmod 700 "$folder"
cd "$folder"
umask 022

for name in postgres_admin db_migrator db_api db_agents db_ingest keycloak_admin; do
  [ -s "${name}_password" ] || openssl rand -hex 24 > "${name}_password"
done

if [ ! -s gateway.crt ]; then
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 365 \
    -keyout gateway.key -out gateway.crt -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" -addext "basicConstraints=critical,CA:FALSE" 2> /dev/null
  chmod 644 gateway.key
fi
