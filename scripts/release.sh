#!/usr/bin/env bash
# Builds, checks, publishes and signs one version. The release workflow runs it.
set -euo pipefail
cd "$(dirname "$0")/.."
version="$1"
: "${REGISTRY:?}"

folder="$(mktemp -d)"
trap 'rm -f "$folder"/*.json "$folder"/*.tgz && rmdir "$folder"' EXIT

publish() {
  local name="$1"
  shift
  # The list of parts and the origin travel with the image.
  docker buildx build --platform linux/arm64 --sbom=true --provenance=mode=max --push \
    --tag "$REGISTRY/$name:$version" --metadata-file "$folder/$name.json" "$@"
  local image
  image="$REGISTRY/$name@$(jq -r '."containerimage.digest"' "$folder/$name.json")"
  # An image with a serious problem that already has a solution gets no signature, and the cluster refuses it.
  docker run --rm -v "$HOME/.docker/config.json:/root/.docker/config.json:ro" \
    aquasec/trivy:0.76.2@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb \
    image --platform linux/arm64 --quiet --ignore-unfixed --severity HIGH,CRITICAL --exit-code 1 "$image"
  cosign sign --yes "$image"
  # The chart gets the digest, so a version always runs the same images.
  sed -i "s|^  $name: \"\"\$|  $name: \"$image\"|" deploy/chart/values.yaml
  grep -qF "$image" deploy/chart/values.yaml
}

publish api api
publish agents --target agents agents
publish ingest --target ingest --build-context policies=data/policies agents

helm package deploy/chart --version "$version" --app-version "$version" --destination "$folder"
digest="$(helm push "$folder/blood-customer-rag-$version.tgz" "oci://$REGISTRY/charts" 2>&1 | tee /dev/stderr \
  | sed -n 's/^Digest: //p')"
cosign sign --yes "$REGISTRY/charts/blood-customer-rag@${digest:?}"
