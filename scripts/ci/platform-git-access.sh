#!/usr/bin/env bash
# Lets this CI job's git (and so uv and SwiftPM) fetch the tagged Platform libraries from the
# private https://github.com/dmfenton/platform.git with no stored secret: the job's GitHub OIDC
# token assumes github-actions-platform-read-codemonet, which signs a workload GitHub App JWT in
# KMS, and GitHub returns a one-hour contents:read token for Platform (mint-platform-token.py).
# A copy of platform's .github/actions/platform-git-access token mode, which this public
# repository cannot use as an action. The job needs `permissions: id-token: write` and a subject
# Platform trusts (pull_request, main, or an environment in ops/infrastructure/workload-github-app.tf).
# Job-scoped: git reads the header from GITHUB_ENV, never the runner account's global config.
# Give the step an id to read the token as `steps.<id>.outputs.token` (actions/checkout of Platform).
# Usage: bash scripts/ci/platform-git-access.sh
set -euo pipefail
# The workload GitHub App ("fenton-workloads") and its installation (Platform's
# ops/infrastructure/workload-github-app.tf); the same values as Chef's CI.
export APP_ID=5971548 INSTALLATION_ID=186962157
token=$(python3 "$(dirname "$0")/mint-platform-token.py")
echo "::add-mask::$token"
basic=$(printf 'x-access-token:%s' "$token" | base64 | tr -d '\n')
echo "::add-mask::$basic"
{
  echo "GIT_CONFIG_COUNT=1"
  echo "GIT_CONFIG_KEY_0=http.https://github.com/dmfenton/platform.git.extraheader"
  echo "GIT_CONFIG_VALUE_0=AUTHORIZATION: basic $basic"
} >> "$GITHUB_ENV"
echo "token=$token" >> "$GITHUB_OUTPUT"
