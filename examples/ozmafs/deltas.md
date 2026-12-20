# Native storage deltas with OzmaDelta

Use `PYTHONPATH=python` from the SDK root. These Python bindings operate on trusted, frozen bytes. They do not open a pool or modify a live database. Keep the documents as private as the underlying storage: native logs can include deleted, uncommitted and otherwise hidden data. Use a separate authorized scope for each resource. [ChangeIR format](../../spec/prose/profiles/change-ir.md#physical-deltas-with-external-prerequisites).

## OpenZFS

Given a completed `zfs send -i pool/data@before pool/data@after` stream saved as `delta.zsend`:

```python
import json
from pathlib import Path
from ozma_sdk.ozma_delta import change_ir_zfs as zfs

doc = zfs.capture(Path('delta.zsend').read_bytes(), scope='example:pool/data')
transport = json.dumps(doc)
received = json.loads(transport)
print(received['native']['fromGuid'], received['native']['toGuid'])
# Compare against the independently established receiver base GUID (16 hex digits).
# stream = zfs.read_stream(received, expected_base=receiver_guid)
entries = [('delta.zsend', zfs.pinned_file(received))]
```

`entries` can be passed to `mount_readonly`. The file is the native stream, not a mounted dataset. The binding follows the [OpenZFS replay record layout](https://github.com/openzfs/zfs/blob/zfs-2.4.4/include/sys/zfs_ioctl.h). It checks framing and checksums, without interpreting every record's semantics or claiming that a particular destination can receive it. Never use embedded names as instructions to choose a destination. No automatic `zfs receive` is supplied.

## SQLite write-ahead log

The mapping needs the exact pre-epoch main database and a consistent WAL prefix from that epoch. In a controlled test, disable automatic checkpointing on the sole writer, complete a successful `wal_checkpoint(TRUNCATE)`, save the base, commit the test writes, and capture the WAL while the writer is idle and still open. See the [executable test](../../conformance/suites/python/test_delta_streams.py). Do not copy an arbitrary live database and its `-wal` independently. Reuse, checkpointing or connection closure can invalidate that pairing. See [SQLite WAL format](https://sqlite.org/fileformat.html#walformat).

```python
from pathlib import Path
from ozma_sdk.ozma_delta import change_ir_wal as wal

base = Path('before.sqlite').read_bytes()
doc = wal.capture(Path('epoch.wal').read_bytes(), base=base, scope='example:database')
print(doc['changes'])
latest = wal.materialize(doc, base=base)
with Path('recovered.sqlite').open('xb') as output:
    output.write(latest)
```

Use `commit_frame=N` to materialize an earlier `wal:N` result. Open the output in a fresh directory without unrelated SQLite sidecars. Verify integrity and application invariants before use. `wal.read_stream(doc)` returns the original WAL; `wal.pinned_file(doc)` exposes those same bytes to OzmaFS. A matching digest checks the input against the capture claim; it cannot prove the writer used that base. No shared-memory index is needed. The implementation is bounded and in-memory, with no live tailing, replication or cross-engine WAL translation.
