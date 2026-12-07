#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
baseline=$root/spec/proto/baseline.bin
release=v0.1.0-dev.11
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

# Rebuild the pinned release, not the candidate. Updating only baseline.bin
# alongside an incompatible change must not defeat the gate.
git archive "$release" spec/proto | tar -x -C "$scratch"
cp buf.yaml "$scratch/"
(cd "$scratch" && buf build --as-file-descriptor-set -o released.bin)
cmp "$scratch/released.bin" "$baseline"
buf lint
buf breaking --against "$baseline"

# Exercise a real regression in ids.proto, absent from the former baseline.
sed -i '/^message NodeId {$/,/^}$/s/string value = 1;/string value = 2;/' "$scratch/spec/proto/ozma/v1/ids.proto"
if (cd "$scratch" && buf breaking --against "$baseline") >"$scratch/result" 2>&1; then
  echo 'breaking NodeId renumber was accepted' >&2
  exit 1
fi
grep -F 'Previously present field "1" with name "value" on message "NodeId" was deleted' "$scratch/result"

# Retain dev.11 even after later snapshots introduce new wire contracts.
# Build each later released tree separately; comparing the candidate to its
# own descriptor on a tag push cannot replace checking the preceding floors.
while read -r tag; do
  [[ -n "$tag" && "$tag" != "$release" ]] || continue
  mkdir "$scratch/$tag"
  git archive "$tag" spec/proto buf.yaml | tar -x -C "$scratch/$tag"
  (cd "$scratch/$tag" && buf build --as-file-descriptor-set -o snapshot.bin)
  buf breaking --against "$scratch/$tag/snapshot.bin"
done < <(git tag --list 'v[0-9]*' --merged HEAD | sort -V | sed -n "/^${release//./\\.}$/,\$p")
