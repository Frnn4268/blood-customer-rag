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

for name in postgres_admin db_migrator db_api db_agents db_ingest db_reports graph_agents graph_ingest keycloak_admin grafana_admin metabase_admin \
  identity_db metabase_db metabase_key; do
  [ -s "${name}_password" ] || openssl rand -hex 24 > "${name}_password"
done
# Compose needs files to mount when the owner has added no key and no address for alerts.
: > no_anthropic_api_key
: > no_alert_webhook_url

certificate() {
  [ -s "$1.crt" ] && return
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 365 \
    -keyout "$1.key" -out "$1.crt" -subj "/CN=$1" \
    -addext "subjectAltName=$2" -addext "basicConstraints=critical,CA:FALSE" 2> /dev/null
  chmod 644 "$1.key"
}
certificate gateway "DNS:localhost,IP:127.0.0.1"
certificate db "DNS:db"
certificate graph "DNS:graph,DNS:localhost"
