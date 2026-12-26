# SPDX-License-Identifier: MIT
"""Read-only block placement for logical snapshots of local aligned volumes."""

from dataclasses import dataclass
from hashlib import sha256

from .ozmapack import _id, _leaf, _require
from .ozmapack_disk import ALIGNMENTS, SLOT, _aligned
from .ozmapack_layout import _digest


@dataclass(frozen=True)
class SnapshotBlock:
    digest: str
    start: int
    length: int
    gap: int


@dataclass(frozen=True)
class SnapshotEstimate:
    package_id: str
    head: str
    source_serial: int
    source_alignment: int
    alignment: int
    reserved: int
    placements: tuple
    blocks: int
    payload_bytes: int
    block_gaps: int
    block_end: int
    catalog_padding: int
    catalog_start: int


def estimate_aligned_snapshot(pack, expected_package, *, expected_head, alignment,
                              max_blocks, max_bytes, max_catalog_start):
    """Bound the prefix of snapshot(..., alignment=alignment) on a fresh destination.

    Requires an idle, stable, trusted local aligned source. Reads all stored
    blocks, including history. Does not estimate catalog size or allocation.
    """
    _id(expected_package)
    _digest(expected_head)
    _require(type(alignment) is int and alignment in ALIGNMENTS, 'invalid destination alignment')
    for value, cap in ((max_blocks, 32768), (max_bytes, 128*1024**2), (max_catalog_start, 2**63-1)):
        _require(type(value) is int and 0 <= value <= cap, 'invalid snapshot limit')
    db, volume = pack.db, pack.volume

    def snapshot():
        _require(pack.db is db and not db.in_transaction and pack.blocks is None
                 and pack.volume is volume and volume is not None and volume.provider is None,
                 'idle local aligned package required')
        _require(pack.id == expected_package and db.execute('SELECT id FROM package LIMIT 2').fetchall()
                 == [(expected_package,)], 'wrong package')
        _require(pack.head == expected_head, 'stale generation')
        latest = volume.latest()
        _require((latest[0], latest[1], latest[2], latest[4], latest[5]) ==
                 (volume.serial, volume.alignment, volume.start, volume.end, expected_head),
                 'stale volume; reopen')
        return latest, db.execute('PRAGMA data_version').fetchone(), db.total_changes

    initial = snapshot()
    cursor = reserved = 2*SLOT
    _require(_aligned(cursor, alignment) <= max_catalog_start, 'catalog start limit')
    placements = []
    payload = 0
    # Mirror ozmapack_disk.export: every stored digest, in primary-key order.
    # One sentinel descriptor detects overflow without fetching another payload.
    rows = db.execute('SELECT hash,data FROM blocks ORDER BY hash LIMIT ?', (max_blocks+1,))
    try:
        for key, descriptor in rows:
            _require(len(placements) < max_blocks, 'snapshot block limit')
            _digest(key)
            _require(type(descriptor) is bytes, 'invalid block span')
            offset, length = volume.span(descriptor)
            _require(offset+length <= volume.start, 'uncommitted block span')
            _require(payload+length <= max_bytes, 'snapshot payload limit')
            start = _aligned(cursor, alignment)
            end = start+length
            _require(_aligned(end, alignment) <= max_catalog_start, 'catalog start limit')
            raw = volume.read(descriptor)
            _require(_leaf(raw) == key or sha256(raw).hexdigest() == key, 'corrupt snapshot block')
            placements.append(SnapshotBlock(key, start, length, start-cursor))
            payload += length
            cursor = end
    finally:
        rows.close()
    _require(snapshot() == initial, 'catalog changed during estimate')
    boundary = _aligned(cursor, alignment)
    return SnapshotEstimate(expected_package, expected_head, initial[0][0], initial[0][1], alignment,
                            reserved, tuple(placements), len(placements), payload, cursor-reserved-payload,
                            cursor, boundary-cursor, boundary)
