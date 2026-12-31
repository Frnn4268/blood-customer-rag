#!/usr/bin/env bash
# Checks the infrastructure without an account: format, types, tests with made-up answers, and unsafe settings.
set -euo pipefail
cd "$(dirname "$0")/.."

folder="$(mktemp -d)"
trap 'chmod -R u+w "$folder" && rm -r "$folder"' EXIT
cp -R infra "$folder/infra"
mkdir "$folder/deploy" && cp -R deploy/flux "$folder/deploy/flux"

tool() { docker run --rm --cap-drop ALL --security-opt no-new-privileges --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -e TF_PLUGIN_CACHE_DIR=/work/.plugins -e TF_IN_AUTOMATION=1 -v "$folder:/work" -w /work/infra "$@"; }
tofu() { tool ghcr.io/opentofu/opentofu:1.13.9@sha256:f5aef7f2632b490e3c289a239d7974497d0583f3df6bfa35e8eb31a367ee5ec0 "$@"; }
mkdir "$folder/.plugins"

tofu fmt -check -recursive
for environment in service environments/dev environments/staging environments/prod; do
  # The lock file has the checksum of every provider. A different one is refused.
  tofu -chdir="$environment" init -backend=false -input=false -lockfile=readonly > /dev/null
  tofu -chdir="$environment" validate
done
tofu -chdir=service test

docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp \
  -v "$PWD/infra:/infra:ro" -e TRIVY_CACHE_DIR=/tmp \
  aquasec/trivy:0.76.2@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb \
  config --quiet --skip-check-update --skip-version-check --exit-code 1 --severity MEDIUM,HIGH,CRITICAL \
  --ignorefile /infra/.trivyignore.yaml /infra
