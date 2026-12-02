#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Fail when the committed TypeScript bindings differ from a fresh codegen run.
# CI runs this after `npm ci`; locally it needs buf (pinned in
# typescript/README.md) and installed dev dependencies.
set -euo pipefail

cd "$(dirname "$0")/.."

if ! command -v buf >/dev/null 2>&1; then
  echo "error: buf not found; install the pinned version from typescript/README.md" >&2
  exit 1
fi

npm --prefix typescript run generate

git diff --exit-code -- typescript/src/gen

untracked="$(git ls-files --others --exclude-standard -- typescript/src/gen)"
if [[ -n "$untracked" ]]; then
  echo "error: codegen produced untracked files:" >&2
  echo "$untracked" >&2
  exit 1
fi
