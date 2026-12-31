#!/usr/bin/env bash
# Checks the chart without a cluster: its values, the objects it renders, and known unsafe settings.
set -euo pipefail
cd "$(dirname "$0")/.."

tool() { docker run --rm -i --network none --read-only --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp \
  -v "$PWD:/repo:ro" -w /repo "$@"; }
helm() { tool -e HOME=/tmp alpine/helm:4.3.3@sha256:7a67b35df96f2ebc295072d4748a82853224c8ea70eed5aaddc107482d0589ba "$@"; }

digest="sha256:$(printf '0%.0s' {1..64})"
values="
images: { api: 'example/api@$digest', agents: 'example/agents@$digest', ingest: 'example/ingest@$digest' }
identity: { issuer: 'https://identity.example.com', jwksUri: 'https://identity.example.com/keys' }
database: { host: db.example.com, ca: '-----BEGIN CERTIFICATE-----', cidrs: [10.0.0.0/16] }
gateway: { ingress: { enabled: true, host: rag.example.com } }
telemetry: { collector: collector.observability.svc }
"
helm lint --strict --quiet deploy/chart -f - <<< "$values"
objects="$(helm template rag deploy/chart -f - <<< "$values" 2> /dev/null)"

# It reads the schemas of Kubernetes from the network, so it is the only one that gets it.
docker run --rm -i --read-only --cap-drop ALL --security-opt no-new-privileges \
  ghcr.io/yannh/kubeconform:v0.8.0@sha256:faffaf43f95aa6425306e1ab8d6fcad72acb9049158f38e574c085ea1ec0f64e \
  -strict -summary -kubernetes-version 1.35.0 - <<< "$objects"

# Trivy only reads files, so the objects go through a folder that is deleted afterwards.
folder="$(mktemp -d)"
trap 'rm -f "$folder/objects.yaml" && rmdir "$folder"' EXIT
printf '%s\n' "$objects" > "$folder/objects.yaml"
chmod 755 "$folder"
tool -v "$folder:/objects:ro" -e TRIVY_CACHE_DIR=/tmp \
  aquasec/trivy:0.76.2@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb \
  config --quiet --skip-check-update --skip-version-check --exit-code 1 --severity MEDIUM,HIGH,CRITICAL \
  --ignorefile deploy/chart/.trivyignore.yaml /objects

# Without a digest or a sign-in server there must be nothing to install.
if helm template rag deploy/chart -f - --set images.api=example/api:latest <<< "$values" > /dev/null 2>&1; then
  echo "The chart accepted an image without a digest." >&2
  exit 1
fi
if helm template rag deploy/chart > /dev/null 2>&1; then
  echo "The chart accepted missing values." >&2
  exit 1
fi
echo "The chart is fine."
