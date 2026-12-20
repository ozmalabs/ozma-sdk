# OzmaFS FUSE reference adapter

See [Register editable views](sessions.md) for private working copies and explicit publication. The optional `pinned` callback connects those same registered views to this read-only mount.

## One dataset as files, Git and SQLite

See [related systems, research and local experiments](../../docs/ozmafs-projection-research.md) for comparisons with Fossil, Kart and DataKit, and the design constraints on writable views.

Add `--views` to the mount command below to expose two additional read-only projections. With Git installed and Python's SQLite `serialize` support enabled, try the following after mounting:

```sh
git --git-dir="$mnt/snapshot.git" show HEAD:items/1.txt
git clone --no-local "$mnt/snapshot.git" "$(mktemp -d)/checkout"
sqlite3 -readonly "$mnt/snapshot.sqlite" 'SELECT path, point, length(body) FROM files ORDER BY path;'
```

The [projection functions](../../python/ozma_sdk/ozmafs_views.py) also work independently of FUSE. `sqlite_file(entries)` returns a pinned, self-contained SQLite image with `files(path TEXT PRIMARY KEY, point TEXT, body BLOB)`. The database includes provider-local point labels; only supply labels approved for disclosure. `git_repository(entries)` returns the files of a bare repository with one synthetic `main` commit, regular mode `100644`, a fixed identity and epoch timestamp. It uses Git plumbing in a temporary directory. Use `--no-local` to avoid hard-linking from the mount. For original Git history use [ChangeIR](../../spec/prose/profiles/change-ir.md).

Both projections read all selected content before mounting, up to 4,096 files and 64 MiB of input bodies per projection. Allow extra space for copies, metadata and Git temporary files. Supply trusted, stable providers. Each projection includes just the original entries; neither includes the other. Writes in a clone or database copy stay local.

## Running the example

One Linux mount can serve files from independent sources. The [OzmaFS interface](../../python/ozma_sdk/ozmafs.py) accepts an iterable of `(relative_name, PinnedFile)` pairs. The [FUSE adapter](../../python/ozma_sdk/ozmafs_fuse.py) builds the directory index once and asks each file's reader for bytes on demand. It knows nothing about a specific database, graph or transport.

From the SDK root, use Python 3.11+, `fusepy==3.0.1`, libfuse 2, `/dev/fuse` access and `fusermount`:

```sh
export PYTHONPATH="$PWD/python"
mnt=$(mktemp -d)
python3 examples/ozmafs/mount.py "$mnt" &
# After mountpoint "$mnt" succeeds:
cat "$mnt/README.txt" "$mnt/items/1.txt"
od -An -tu1 -j65534 -N4 "$mnt/computed/ramp.bin"  # 254 255 0 1
fusermount -u "$mnt"
```

The demonstration mixes immutable bytes, SQLite BLOBs held in a read transaction and a generated one-MiB file. To supply a different backend, provide a callback to `PinnedFile(point, size, read_at)` and call `mount_readonly(mountpoint, entries)`. The opaque point label is local to its provider. Bind the reader to the selected version for the entire foreground call. Return exactly the requested byte count, or raise `OSError` on unavailable data. OzmaFS clips requests at EOF. Keep connections and pins alive until unmount. For providers without stable ranged reads, snapshot authorized bytes first with `PinnedFile.from_bytes` or decline the mount.

This optional example is single-threaded, fixed-membership, owner-only and read-only. Use trusted callbacks and a private empty mountpoint. No live invalidation, writeback, streaming, network service or admission broker is supplied. See [code and Git inputs](../code-graph/README.md) for a second composition. Run `OZMA_TEST_FUSE=1 PYTHONPATH=python python3 -m unittest discover -s conformance/suites/python` to include real mount tests.
