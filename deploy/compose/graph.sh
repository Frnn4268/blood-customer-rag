#!/bin/sh
# Starts FalkorDB with encrypted connections only and one user per service, each limited to what it needs.
set -eu
hash() { tr -d '\n' < "/run/secrets/$1" | sha256sum | cut -d ' ' -f 1; }
umask 077
# The agents get no read-only key pattern, because the server refuses GRAPH.RO_QUERY with one. That command cannot write.
cat > /tmp/users.acl << EOF
user default off
user ingest on #$(hash graph_ingest_password) ~products ~products:new +graph.query +graph.ro_query +graph.list +graph.delete +rename +ping +info
user agents on #$(hash graph_agents_password) ~products +graph.ro_query +ping +info
EOF
exec valkey-server --port 0 --tls-port 6379 --tls-auth-clients no \
  --tls-cert-file /run/secrets/graph.crt --tls-key-file /run/secrets/graph.key --tls-ca-cert-file /run/secrets/graph.crt \
  --aclfile /tmp/users.acl --dir /var/lib/falkordb/data --save 60 1 \
  --loadmodule /var/lib/falkordb/bin/falkordb.so TIMEOUT_MAX 60000 TIMEOUT_DEFAULT 60000 MAX_QUEUED_QUERIES 25
