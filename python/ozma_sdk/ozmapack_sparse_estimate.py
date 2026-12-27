# SPDX-License-Identifier: MIT
"""Read-only branch and source leaf estimates for bounded sparse edits."""

from dataclasses import dataclass, field

from .ozmapack import CHUNK, FANOUT, GROUP_LEAF, PAGE, _LAYOUTS, _require
from .ozmapack_layout import LayoutCheck, check_layout_strict


@dataclass(frozen=True)
class SparseRebuildEstimate:
    source: LayoutCheck  # package, historical pin, geometry and actual preflight costs
    layout: str
    operation: str
    offset: int | None
    length: int | None
    result_size: int
    revalidation_nodes: int
    revalidation_branches: int
    revalidation_edges: int
    rebuild_branches: int  # counts repeated reads
    rebuild_edges: int
    authority: str = field(default='none', init=False)

    @property
    def writer_leaf_reads(self) -> int:
        """Old leaf reads during rebuild, counting repeated references separately."""
        return self._leaf_cost()[0]

    @property
    def writer_leaf_bytes(self) -> int:
        """Full old leaf lengths read, excluding output deduplication comparisons."""
        return self._leaf_cost()[1]

    def _leaf_cost(self):
        old = self.source.logical_bytes
        if not old or not self.result_size:
            return 0, 0
        unit = {'stream': CHUNK, 'grouped': GROUP_LEAF, 'paged': PAGE}[self.layout]
        if self.operation == 'truncate':
            boundary = min(old, self.result_size)
            if boundary % unit == 0:
                return 0, 0
            # Shrink reads the old leaf before slicing the retained prefix.
            return 1, min(unit, old - boundary // unit * unit)

        start = self.offset
        stop = min(old, start + self.length)
        if self.operation == 'punch':
            # Only partially covered boundary leaves are read, at most once each.
            reads = total = 0
            for base in {start // unit * unit, (stop - 1) // unit * unit}:
                end = min(base + unit, old)
                if start > base or stop < end:
                    reads += 1
                    total += end - base
            return reads, total

        # Writes copy even fully overwritten leaves. A gap beyond EOF extends
        # the old short tail without reading any of the new zero leaves.
        first = min(start, old) // unit
        after = (stop + unit - 1) // unit
        return after - first, min(old, after * unit) - first * unit


def estimate_sparse_rebuild(pack, expected_package, pin, *, layout, operation, max_nodes, max_edges,
                            size=None, offset=None, length=None):
    """Estimate one bounded sparse edit on a trusted, stable local source.

    Supply size for truncate, or offset and length for punch or sparse_write.
    Write length is the byte count; no payload is needed. The source check
    charges its own nodes and edges. The writer revalidates and then reads
    rebuild_branches with rebuild_edges child slots. These predictions depend
    on the current traversal and must be retested when it changes.

    Historical estimates grant no authority. Check head and revision at write
    time and enforce writer limits independently. Content no-ops can still
    fail after decoding. The leaf properties use geometry alone; they do not
    verify payloads, enforce limits or predict storage or physical I/O.
    """
    _require(type(layout) is str and layout in _LAYOUTS, 'invalid layout')
    _require(type(operation) is str and operation in ('truncate', 'punch', 'sparse_write'),
             'invalid sparse operation')
    if operation == 'truncate':
        _require(offset is None and length is None and type(size) is int and 0 <= size < 2**63,
                 'invalid truncate')
    else:
        _require(size is None and type(offset) is int and 0 <= offset < 2**63, 'invalid offset')
        _require(type(length) is int and 0 < length < 2**63, 'invalid length')
        if operation == 'sparse_write':
            _require(length <= 8 * 1024**2 and offset + length < 2**63, 'invalid sparse write')

    source = check_layout_strict(pack, expected_package, pin, max_nodes=max_nodes, max_edges=max_edges)
    _require(layout in source.compatible, 'incompatible source')
    old = source.logical_bytes
    if operation == 'truncate':
        _require(size != old, 'unchanged binding')
    elif operation == 'punch':
        size = old
        end = min(offset + length, old)
        _require(offset < end, 'unchanged binding')
    else:
        end = offset + length
        size = max(old, end)

    # Count logical positions, not unique hashes. The grouped writer always
    # unwraps a nonempty source, even when discarding the whole tree.
    wrapper = int(layout == 'grouped' and old > 0)
    branches = edges = wrapper
    unit = {'stream': CHUNK, 'grouped': GROUP_LEAF, 'paged': PAGE}[layout]
    for level in range(1, source.height - wrapper + 1):
        width = CHUNK if level == 1 and layout != 'stream' else unit * FANOUT
        positions = set()
        if operation == 'punch':
            # Fully covered branches, including short tails, are synthesized.
            for i in (offset // width, (end - 1) // width):
                if i * width < offset or min((i + 1) * width, old) > end:
                    positions.add(i)
        elif size:
            # Shrink descends through partial parents. Growth extends a short
            # tail, even when the write starts beyond that tail's branch.
            boundary = min(old, size)
            if old != size and boundary % width:
                positions.add(boundary // width)
            if operation == 'sparse_write' and offset < old:
                positions.update(range(offset // width, (min(end, old) - 1) // width + 1))
        branches += len(positions)
        for i in positions:
            span = min(width, old - i * width)
            edges += (span + unit - 1) // unit
        unit = width
    return SparseRebuildEstimate(source, layout, operation, offset, length, size,
                                 source.nodes, source.branches, source.edges, branches, edges)
