# Mount an OzmaDS code snapshot

This example supplies entries to the generic [OzmaFS FUSE adapter](../ozmafs/README.md). The 64 MiB snapshot limit and graph selectors below belong to this example. OzmaFS itself has no graph dependency.

This optional Linux example exposes a private, read-only file view of locally supplied code points. Install `fusepy==3.0.1` in a virtual environment with access to libfuse 2, `/dev/fuse` and `fusermount`. The SDK binding itself requires only Python 3.11+. Run from this SDK checkout. Use only trusted local inputs.

```sh
export PYTHONPATH="$PWD/python"
graph=conformance/golden/code-graph-draft-1.json
mnt=$(mktemp -d)
python3 examples/code-graph/mount.py "$mnt" --graph src/lib.rs "$graph" "$(jq -r .head "$graph")" &
```

Once mounted, `cat "$mnt/src/lib.rs"` prints the `//x` comment with its original CRLF. `fusermount -u "$mnt"` releases the mount. To build the Ozagia pilot, use a fresh empty directory and point `crate` at its `examples/program-graph` directory:

```sh
mnt=$(mktemp -d)
out=$(mktemp -d)
python3 examples/code-graph/mount.py "$mnt" \
  --graph src/lib.rs "$crate/program.json" "$(jq -r .head "$crate/program.json")" \
  --file Cargo.toml "$crate/Cargo.toml" --file Cargo.lock "$crate/Cargo.lock" \
  --file tests/contract.rs "$crate/tests/contract.rs" &
# After mountpoint "$mnt" reports success:
cargo test --manifest-path "$mnt/Cargo.toml" --target-dir "$out" --locked --offline
fusermount -u "$mnt"
```

Run `OZMA_TEST_FUSE=1 PYTHONPATH=python python3 -m unittest discover -s conformance/suites/python -p test_code_graph_mount.py` to mount two revisions simultaneously and verify that removing the backing document leaves both views readable and read-only.

For a [ChangeIR Git snapshot](../../spec/prose/profiles/change-ir.md), use `--git-file MOUNT_NAME HISTORY_JSON QUALIFIED_COMMIT GIT_PATH` once per regular file. For example, use `--git-file src/lib.rs "$out/history.json" "sha1:$(git -C "$repo" rev-parse HEAD)" src/lib.rs` with a SHA-1 repository. Use `sha256:` with SHA-256 repositories. The commit must be in the snapshot. The example never follows symlinks or gitlinks; it exposes bytes without Git filters. Each input mapping counts toward the size budget, including repeated uses of the same history file.

`--graph` takes mount-relative name, document and exact revision. `--file` explicitly includes ordinary companion bytes. The example snapshots up to 256 entries and 64 MiB total input in memory before serving. It exposes no backing directory, graph history, implicit files or writer. Remount to change points. Separate mounts can present distinct session snapshots simultaneously. This is a local adapter, with no remote admission, lease revocation or distributed snapshot guarantee. A noexec mount does not sandbox a compiler or test binary.
## Installed language providers

Register a trusted, installed Python package using a `pyproject.toml` entry point:

```toml
[project.entry-points."ozma.code_graph.v1"]
example = "example_language:ingest"
```

`ingest(relative_path, source_bytes)` returns an `org.ozma.data.code-graph/1`
document with source authority and an exact lossless projection. The name is the
file extension without a dot. `ozma_sdk.code_languages.ingest` checks the retained
chain, authority, path and bytes. Duplicate extensions fail. Install providers
in the trusted application environment, never from the indexed repository. Restart
the application and rebuild its index after installation. Parsing, diagnostics
and language-specific transformations are separate capabilities.
