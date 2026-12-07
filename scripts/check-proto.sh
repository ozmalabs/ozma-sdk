#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
baseline=$root/spec/proto/baseline.bin
# Compatibility floor: the newest release tag before the candidate. After each
# tag, advance this pin and rebuild baseline.bin from that tag.
release=v0.1.0-dev.11
version=v$(cat VERSION)
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
status=0
# Semver order: a pre-release sorts before its release (v0.1.0-dev.11 < v0.1.0).
semver_sort() { sed 's/-/~/' | sort -V | sed 's/~/-/'; }
fail() {
  echo "error: $*" >&2
  status=1
}

if [[ $(git rev-parse --is-shallow-repository) == true ]]; then
  echo 'error: release tags need a full clone (fetch-depth: 0)' >&2
  exit 1
fi

head=$(git rev-parse HEAD)
released=()
previous=
while read -r tag; do
  [[ -n "$tag" ]] || continue
  released+=("$tag")
  if [[ $(git rev-parse "$tag^{commit}") == "$head" ]]; then
    [[ $tag == "$version" ]] || fail "tag $tag does not match VERSION ($version)"
  else
    previous=$tag
  fi
done < <(git tag --list 'v[0-9]*' --merged HEAD | semver_sort)

[[ $previous == "$release" ]] ||
  fail "compatibility floor $release is not the previous release ${previous:-<none>}; rebuild baseline.bin from it (spec/proto/README.md)"
[[ $(printf '%s\n' "$release" "$version" | semver_sort | head -n 1) == "$release" ]] ||
  fail "VERSION $version precedes compatibility floor $release"

# Rebuild the pinned release, not the candidate. Updating only baseline.bin
# alongside an incompatible change must not defeat the gate.
floor=$scratch/floor
mkdir "$floor"
git archive "$release" spec/proto | tar -x -C "$floor"
cp buf.yaml "$floor/"
(cd "$floor" && buf build --as-file-descriptor-set -o released.bin)
cmp -s "$floor/released.bin" "$baseline" || fail "baseline.bin is not built from $release"
buf lint || fail 'buf lint'
buf breaking --against "$baseline" || fail "breaking change against floor $release"

# Exercise a real regression in ids.proto, absent from the former baseline.
sed -i '/^message NodeId {$/,/^}$/s/string value = 1;/string value = 536870000;/' "$floor/spec/proto/ozma/v1/ids.proto"
if (cd "$floor" && buf breaking --against "$baseline") >"$scratch/result" 2>&1; then
  fail 'breaking NodeId renumber was accepted'
elif ! grep -qF 'Previously present field "1" with name "value" on message "NodeId" was deleted' "$scratch/result"; then
  cat "$scratch/result" >&2
  fail 'NodeId renumber failed for an unexpected reason'
fi

# Every reachable release stays a floor, so advancing the pin cannot hide a
# regression against an earlier snapshot, and a field added after the pin
# cannot disappear before the pin is advanced.
for tag in "${released[@]}"; do
  mkdir "$scratch/$tag"
  git archive "$tag" spec/proto | tar -x -C "$scratch/$tag"
  cp buf.yaml "$scratch/$tag/"
  (cd "$scratch/$tag" && buf build --as-file-descriptor-set -o snapshot.bin)
  buf breaking --against "$scratch/$tag/snapshot.bin" || fail "breaking change against release $tag"
done

exit "$status"
