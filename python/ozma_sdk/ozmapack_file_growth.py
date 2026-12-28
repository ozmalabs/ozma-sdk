# SPDX-License-Identifier: MIT
"""Observed v1 aligned file lengths for a caller-recorded append-only run."""
from dataclasses import dataclass
from hashlib import sha256
import os

from .ozmapack import _require
from .ozmapack_disk import SLOT, _aligned
from .ozmapack_layout import _digest


@dataclass(frozen=True)
class CatalogPoint:
    serial: int
    head: str
    start: int
    length: int
    digest: bytes


@dataclass(frozen=True)
class FileGrowth:
    point: CatalogPoint
    reserved: int
    retained_bytes: int
    added_bytes: int  # this publication's payload, including all blocks at serial zero
    block_gaps: int
    catalog_padding: int
    superseded_catalogs: int
    suffix: int
    file_length: int

    @property
    def published_end(self) -> int:
        """Committed logical EOF, excluding any unpublished suffix."""
        return self.point.start + self.point.length


def measure_file_growth(pack, expected_package, *, expected_head, previous,
                        max_blocks, max_catalog_bytes):
    """Observe a verified, stable read-only local volume, without inferring allocation.

    Start at serial zero (including a fresh logical repack). Retain point once
    per publication and pass all preceding points, in order, from this file.
    Requires trusted checkpoints and ordinary aligned writes only: no imported
    ranges, reflinks or other untracked extents. Only the caller can attest to
    that provenance. Does not verify history, reserve space or authorize edits.
    """
    _digest(expected_head)
    _require(type(max_blocks) is int and 0 <= max_blocks <= 32768
             and type(max_catalog_bytes) is int and 0 <= max_catalog_bytes <= 128*1024**2,
             'invalid file growth limits')
    _require(type(previous) is tuple and len(previous) < 1024, 'invalid checkpoint count')
    v, db = pack.volume, pack.db

    def snapshot():
        _require(v is not None and pack.volume is v and v.provider is None and not pack.writable
                 and pack.blocks is None and pack.db is db and not db.in_transaction,
                 'idle read-only local aligned package required')
        _require(type(expected_package) is str and pack.id == expected_package
                 and pack.head == expected_head, 'wrong package or head')
        latest = v.latest()
        _require((latest[0], latest[1], latest[2], latest[4], latest[5]) ==
                 (v.serial, v.alignment, v.start, v.end, expected_head), 'stale volume')
        info = os.fstat(v.file.fileno())
        _require(os.path.samestat(info, pack.path.stat()), 'replaced package path')
        return latest, info.st_size, info.st_mtime_ns, info.st_ctime_ns, db.total_changes, db.execute('PRAGMA data_version').fetchone()

    initial = snapshot()
    serial, alignment, start, size, end, head, digest = initial[0]
    _require(serial == len(previous), 'incomplete checkpoint history')
    point = CatalogPoint(serial, head, start, size, digest)
    points = previous + (point,)
    # Serial zero can already contain many logical generations after repacking.
    heads = db.execute('SELECT hash FROM generations ORDER BY seq DESC LIMIT ?', (len(points),)).fetchall()
    cursor = 2*SLOT
    catalogs = 0
    for i, item in enumerate(points):
        _require(type(item) is CatalogPoint and type(item.serial) is int and item.serial == i
                 and type(item.start) is int and type(item.length) is int and item.length > 0
                 and cursor <= item.start and item.start + item.length <= end
                 and type(item.digest) is bytes and len(item.digest) == 32,
                 'invalid catalog point')
        _digest(item.head)
        _require(len(heads) == len(points) and heads[-1-i][0] == item.head, 'checkpoint head mismatch')
        catalogs += item.length
        _require(catalogs <= max_catalog_bytes, 'catalog byte limit')
        check = sha256()
        for pos in range(0, item.length, 262144):
            n = min(262144, item.length-pos)
            raw = os.pread(v.file.fileno(), n, item.start+pos)
            _require(len(raw) == n, 'short catalog read')
            check.update(raw)
        _require(check.digest() == item.digest, 'catalog mismatch')
        cursor = item.start + item.length

    spans = []
    rows = db.execute('SELECT data FROM blocks LIMIT ?', (max_blocks+1,))
    for index, (descriptor,) in enumerate(rows):
        _require(index < max_blocks, 'block limit')
        span = v.span(descriptor)
        # Empty blocks occupy no interval and can share a catalog boundary.
        if span[1]:
            spans.append(span)
    spans.sort(reverse=True)
    cursor = 2*SLOT
    payload = gaps = padding = 0
    for item in points:
        added = 0
        while spans and spans[-1][0] < item.start:
            offset, length = spans.pop()
            _require(offset == _aligned(cursor, alignment), 'unexpected block placement')
            gaps += offset - cursor
            added += length
            cursor = offset + length
        payload += added
        _require(item.start == _aligned(cursor, alignment), 'unexpected catalog placement')
        padding += item.start - cursor
        cursor = item.start + item.length
    _require(not spans and 2*SLOT + payload + gaps + padding + catalogs == end, 'inconsistent file length')
    _require(snapshot() == initial, 'volume changed during measurement')
    return FileGrowth(point, 2*SLOT, payload, added, gaps, padding, catalogs-size, initial[1]-end, initial[1])
