# SPDX-License-Identifier: MIT
"""Live aligned evidence for the optional verified edit comparison ceiling."""
from dataclasses import dataclass
import os

from .ozmapack import _require
from .ozmapack_disk import ALIGNMENTS
from .ozmapack_file_growth import CatalogPoint, measure_file_growth


@dataclass(frozen=True)
class AlignedEvidence:
    pack: object  # independently trusted, freshly opened, read-only aligned handle
    points: tuple  # complete trusted checkpoint sequence, including current point


@dataclass(frozen=True)
class FileCeiling:
    alignment: int
    max_length: int
    evidence: tuple  # one AlignedEvidence per layout, in selection order
    max_points: int
    max_catalog_bytes: int
    max_blocks: int
    max_payload_bytes: int
    max_rows: int


class _Incomplete(Exception):
    pass


def _limits(rule, width):
    _require(type(rule) is FileCeiling and type(rule.alignment) is int and rule.alignment in ALIGNMENTS,
             'invalid file ceiling')
    for n,cap in ((rule.max_length,2**63-1), (rule.max_points,32768), (rule.max_catalog_bytes,1<<32),
                  (rule.max_blocks,1048576), (rule.max_payload_bytes,1<<32), (rule.max_rows,16384)):
        _require(type(n) is int and 0 <= n <= cap, 'invalid file limit')
    _require(type(rule.evidence) is tuple and len(rule.evidence) <= width, 'invalid file evidence')
    if len(rule.evidence) < width:
        raise _Incomplete('missing aligned evidence')
    total = 0
    for item in rule.evidence:
        _require(type(item) is AlignedEvidence and type(item.points) is tuple and len(item.points) <= 1024,
                 'invalid aligned evidence')
        if not item.points:
            raise _Incomplete('missing checkpoints')
        total += len(item.points)
        if total > rule.max_points:
            raise _Incomplete('file checkpoint limit')
        _require(all(type(p) is CatalogPoint and type(p.serial) is int and type(p.head) is str
                     and type(p.start) is int and type(p.length) is int and type(p.digest) is bytes
                     for p in item.points), 'invalid checkpoint')


def _state(rule, options):
    result = []
    for item,t in zip(rule.evidence, options, strict=True):
        p = item.pack
        db, v = p.db, p.volume
        m = t.manifest
        _require(not p.writable and not db.in_transaction and p.blocks is None and v is not None
                 and v.provider is None, 'idle local aligned reader required')
        _require(p.id == m.context.package_id and p.head == m.tip, 'wrong aligned package or head')
        latest = v.latest()
        serial, alignment, start, length, end, head, digest = latest
        _require((serial,alignment,start,end,head) == (v.serial,v.alignment,v.start,v.end,m.tip)
                 and alignment == rule.alignment, 'stale or misaligned volume')
        if len(item.points) < serial+1:
            raise _Incomplete('missing checkpoints')
        _require(len(item.points) == serial+1 and item.points[-1] == CatalogPoint(serial,head,start,length,digest),
                 'wrong current checkpoint')
        info = os.fstat(v.file.fileno())
        _require(os.path.samestat(info,p.path.stat()), 'replaced aligned path')
        result.append((db,v,latest,info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns,
                       db.total_changes,db.execute('PRAGMA data_version').fetchone()))
    return tuple(result)


def _measure(rule, options, previews, edits):
    catalogs, blocks, payload, rows = rule.max_catalog_bytes, rule.max_blocks, rule.max_payload_bytes, rule.max_rows
    results = []
    for item,t,v,cost in zip(rule.evidence, options, previews, edits, strict=True):
        p = item.pack
        if cost.retained_blocks > blocks or cost.retained_bytes > payload:
            raise _Incomplete('file block or payload limit')
        try:
            g = measure_file_growth(p, t.manifest.context.package_id, expected_head=t.manifest.tip,
                                    previous=item.points[:-1], max_blocks=cost.retained_blocks,
                                    max_catalog_bytes=min(128<<20,catalogs))
        except ValueError as exc:
            if str(exc) == 'catalog byte limit':
                raise _Incomplete(str(exc)) from exc
            raise
        _require(g.point == item.points[-1] and g.retained_bytes == cost.retained_bytes,
                 'aligned checkpoint or payload mismatch')
        catalogs -= g.superseded_catalogs + g.point.length
        blocks -= cost.retained_blocks
        payload -= cost.retained_bytes
        # Compare logical tables exactly, including evidence and historical revisions.
        for table,order in (('package','id'), ('generations','seq'), ('changes','seq,position'),
                            ('revisions','hash'), ('relations','revision')):
            sql = f'SELECT * FROM {table} ORDER BY {order} LIMIT ?'
            left,right = (db.execute(sql,(rows+1,)) for db in (v.pack.db,p.db))
            try:
                for expected in left:
                    if not rows:
                        raise _Incomplete('file history row limit')
                    _require(expected == right.fetchone(), 'aligned history mismatch')
                    rows -= 1
                _require(right.fetchone() is None, 'extra aligned history')
            finally:
                left.close()
                right.close()
        # The compact inventory was checked by the edit comparison. A matching
        # total alone cannot establish block identity or payload integrity.
        sql = 'SELECT hash FROM blocks ORDER BY hash LIMIT ?'
        keys = [row[0] for row in p.db.execute(sql,(cost.retained_blocks+1,))]
        _require(len(keys) == cost.retained_blocks and keys == [row[0] for row in
                 v.pack.db.execute(sql,(cost.retained_blocks+1,))], 'aligned block set mismatch')
        for key in keys:
            _require(v.pack.block(key) == p.block(key), 'aligned payload mismatch')
        results.append(g)
    return results
