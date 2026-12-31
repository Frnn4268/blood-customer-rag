#!/bin/sh
# Scans the whole Git history, which the pre-commit hook does not cover.
set -eu
root=$(git rev-parse --show-toplevel)
# In a worktree the history is outside of the root. Without this, the scan finds nothing and passes.
history=$(git rev-parse --path-format=absolute --git-common-dir)
exec docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges \
  -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0=/repo \
  -v "$root:/repo:ro" -v "$history:$history:ro" \
  ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f \
  git --no-banner --redact /repo
