# Edit one inventory through three clients

This domain uses the [shared OzmaFS sessions API](../ozmafs/sessions.md). New manifests group per-view metadata under `views`. Earlier inventory manifests and unmarked inventory databases remain readable. Regenerate any previously saved preview before publishing: candidate identity now includes the domain recipe.

This local OzmaFS/OzmaDS pilot uses a private SQLite authority. Each checkout creates three independent working copies at one generation: ordinary JSON files, a standalone SQLite database and an initialized Git repository. Each client can use its own tools. A proposal compares a selected copy with its retained base; publication combines field edits in one SQLite transaction.

Run from the SDK root with Python 3.11+, Git and `sqlite3` and `jq` for these shell examples. Use a private directory on a local filesystem. The seed contains fictitious calibration data.

```sh
export PYTHONPATH="$PWD/python"
tmp=$(mktemp -d)
inv() { python3 -m ozma_sdk.inventory "$tmp/inventory" "$@"; }
inv init examples/inventory/seed.json
a=$(inv checkout alice)
b=$(inv checkout bob)
c=$(inv checkout carol)

# Edit the same device independently through three interfaces.
jq '.name="Ceiling Fan"' "$a/files/devices/1.json" > "$tmp/edit"
mv "$tmp/edit" "$a/files/devices/1.json"
sqlite3 "$b/inventory.sqlite" 'UPDATE devices SET "limit"=70 WHERE id=1;'
jq '.location_id=2' "$c/git/devices/1.json" > "$tmp/edit"
mv "$tmp/edit" "$c/git/devices/1.json"
git -C "$c/git" -c user.name=Carol -c user.email=carol@example.org commit -am 'Move fan'

inv diff alice:files bob:sqlite carol:git
inv preview alice:files bob:sqlite carol:git > "$tmp/review.json"
cat "$tmp/review.json"
inv publish alice:files bob:sqlite carol:git --expected "$(jq -r .candidate "$tmp/review.json")"
inv history > "$tmp/history.json"
```

Generation 1 contains `Ceiling Fan` at location 2 with limit 70. Calibration remains in the private authority. `history` emits [ChangeIR](../../spec/prose/profiles/change-ir.md) with one public snapshot per published generation. A fresh checkout sees the new state. Existing copies remain private and unchanged. Use a new session name to refresh.

## Conflict and review rules

- Each session's `manifest.json` records the scope, base generation, logical state digest, recipe, editable fields, original Git commit and SQLite image digest. Keep it outside the editable views. Only `name`, `location_id` and `limit` on existing devices are writable. Table definitions, record identities and locations are fixed. Keys identify rows, so a SQL operation that preserves the complete key set is interpreted as field updates at those keys.
- Finish saves and close writers before collection. Commit Git edits locally; import reads the clean descendant commit. SQLite reads a consistent transaction. The JSON tree and the three clients together have no filesystem-wide transaction. `diff` shows the selected proposals and their public bases. `preview` checks the combination without advancing the head; its `generation` is the observed head. `publish --expected` rejects changed logical proposals, selection, order, scope, resulting state or head. Omitting `--expected` permits a fresh preview and publication in one invocation.
- Equal edits coalesce. Independent fields replay on the latest state. Competing values and invalid combined states reject the entire batch. For example, editing Alice's original limit to 65 after the example will conflict with the published 70. A no-op creates no revision. A writer racing between preview and commit must retry against the new generation. The merge checks current field values; it does not track intermediate changes that returned to the original value or arbitrary read dependencies.
- This is a trusted single-user demonstration. Protect the entire root and its retained history. Private fields are omitted from projections, but local processes with access to the authority can read them. Use only trusted repositories and databases. No remote admission, automated conflict notifications, distributed coordination, durable per-request receipts or external device actuation is provided.

## Browse retained generations

With the [optional Linux FUSE dependencies](../ozmafs/README.md) installed:

```sh
mkdir "$tmp/mount"
inv mount "$tmp/mount" --generation 0 &
# Once mounted:
cat "$tmp/mount/devices/1.json"
sqlite3 -readonly "$tmp/mount/inventory.sqlite" 'SELECT * FROM devices;'
git clone --no-local "$tmp/mount/inventory.git" "$tmp/clone"
fusermount -u "$tmp/mount"
```

The mount is read-only and pinned; omitting `--generation` selects the latest generation at mount time. Mounted Git is a synthetic one-commit snapshot. Publish changes through selected private checkouts only. Snapshots are materialized in memory; the [Git projection limits](../ozmafs/README.md) apply. This pilot targets small inventories.

Run `PYTHONPATH=python python3 -m unittest discover -s conformance/suites/python -p 'test_inventory*.py'`. Set `OZMA_TEST_FUSE=1` to also clone and query two simultaneously mounted generations.
