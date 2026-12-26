# SPDX-License-Identifier: MIT
"""Bounded physical readback of a freshly opened logical aligned snapshot."""

from dataclasses import dataclass
from hashlib import sha256
import os

from .ozmapack import _id, _leaf, _require
from .ozmapack_disk import ALIGNMENTS, SPAN
from .ozmapack_layout import _digest
from .ozmapack_snapshot_estimate import SnapshotEstimate, estimate_aligned_snapshot


@dataclass(frozen=True)
class SnapshotReadback:
    estimate: SnapshotEstimate
    catalog_bytes: int
    committed_end: int
    file_length: int


def check_snapshot_readback(source, destination, expected_package, *, expected_head, alignment,
                            max_blocks, max_bytes, max_length):
    """Check a serial-zero aligned repack, not logical history or permissions.

    Supply separate stable local read-only handles. Independently authorize
    access and verify both packages. max_bytes bounds each side's payload;
    max_length is an inclusive limit on the finished destination file.
    """
    _id(expected_package)
    _digest(expected_head)
    _require(type(alignment) is int and alignment in ALIGNMENTS, 'invalid alignment')
    _require(type(max_length) is int and 0 <= max_length < 2**63, 'invalid length limit')

    def state(pack):
        db, v = pack.db, pack.volume
        _require(not pack.writable and not db.in_transaction and pack.blocks is None
                 and v is not None and v.provider is None, 'idle read-only local aligned package required')
        _require(pack.id == expected_package and db.execute('SELECT id FROM package LIMIT 2').fetchall()
                 == [(expected_package,)], 'wrong package')
        _require(pack.head == expected_head, 'stale generation')
        latest = v.latest()
        _require((latest[0], latest[1], latest[2], latest[4], latest[5]) ==
                 (v.serial, v.alignment, v.start, v.end, expected_head), 'stale volume; reopen')
        info = os.fstat(v.file.fileno())
        _require(os.path.samestat(info, pack.path.stat()), 'replaced package path')
        return ((info.st_dev, info.st_ino), latest, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
                db, v, db.total_changes, db.execute('PRAGMA data_version').fetchone())

    src, dst = state(source), state(destination)
    _require(src[0] != dst[0], 'distinct files required')
    serial, actual, start, size, end, _, _ = dst[1]
    _require(serial == 0 and actual == alignment, 'expected fresh snapshot at requested alignment')
    _require(start+size == end == dst[2], 'unexpected snapshot length')
    _require(end <= max_length, 'snapshot length limit')
    estimate = estimate_aligned_snapshot(source, expected_package, expected_head=expected_head,
                                         alignment=alignment, max_blocks=max_blocks, max_bytes=max_bytes,
                                         max_catalog_start=max_length)
    _require(estimate.catalog_start == start, 'snapshot catalog offset mismatch')
    rows = destination.db.execute('SELECT hash,data FROM blocks ORDER BY hash LIMIT ?', (estimate.blocks+1,))
    try:
        for block in estimate.placements:
            descriptor = SPAN.pack(block.start, block.length)
            _require(rows.fetchone() == (block.digest, descriptor),
                     'snapshot block or extent mismatch')
            raw = destination.volume.read(descriptor)
            _require(_leaf(raw) == block.digest or sha256(raw).hexdigest() == block.digest,
                     'corrupt destination block')
        _require(rows.fetchone() is None, 'extra snapshot block')
    finally:
        rows.close()
    _require(state(source) == src and state(destination) == dst, 'snapshot changed during readback')
    return SnapshotReadback(estimate, size, end, dst[2])
