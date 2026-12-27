# SPDX-License-Identifier: MIT
"""Read-only source decoding estimates for ordinary Workspace.append."""
from dataclasses import dataclass, field

from .ozmapack import CHUNK, FANOUT, GROUP_LEAF, PAGE, _LAYOUTS, _id, _require
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest, _guard_branch, check_layout_strict


@dataclass(frozen=True)
class AppendEstimate:
    package_id: str
    pin: Pin
    root: str
    logical_bytes: int
    height: int
    layout: str
    length: int
    result_size: int
    preflight_branches: int
    preflight_slots: int
    writer_inspection_slots: int
    writer_inspection_branches: int
    writer_tail_slots: tuple[int, ...]  # fanout of each reread, including the grouped wrapper
    writer_leaf_reads: int
    writer_leaf_bytes: int
    authority: str = field(default='none', init=False)

    @property
    def writer_edges(self):
        return self.writer_inspection_slots + sum(self.writer_tail_slots)


def estimate_append(pack, expected_package, pin, *, layout, length, max_edges):
    """Estimate ordinary append on a trusted, verified, stable local binding.

    length is the number of bytes to append. max_edges (0..65536) bounds
    preflight branch JSON slots only. No leaf payload is read. Grouped uses
    the writer's 8192-node shape limit. Stream and paged follow the right
    edge, so success does not establish full layout compatibility.

    Historical estimates grant no authority. Check head and revision again
    before appending. Retest after writer traversal changes. Costs exclude
    checked_append, output deduplication comparisons, storage and general I/O.
    """
    _require(type(expected_package) is str and expected_package == pack.id, 'wrong package')
    _require(type(pin) is Pin, 'invalid pin')
    _digest(pin.generation)
    _digest(pin.revision)
    _id(pin.resource)
    _id(pin.representation)
    _require(not pack.db.in_transaction and pack.blocks is None
             and (pack.volume is None or pack.volume.provider is None), 'committed local package required')
    _require(type(max_edges) is int and 0 <= max_edges <= 65536, 'invalid edge limit')
    _require(type(layout) is str and layout in _LAYOUTS, 'invalid layout')
    r = pack.resolve(pin.resource, pin.representation, at=pin.generation)
    _require(r.revision == pin.revision, 'revision mismatch')
    _require(r.kind == 'bytes', 'append requires plain bytes')
    _require(type(length) is int and 0 < length <= 8 * 1024**2 and r.size + length < 2**63, 'invalid append')

    unit = {'stream': CHUNK, 'paged': PAGE, 'grouped': GROUP_LEAF}[layout]
    capacity = [unit] if layout == 'stream' or not r.size else [unit, CHUNK]
    while capacity[-1] < r.size:
        capacity.append(capacity[-1] * FANOUT)
    grouped = layout == 'grouped' and r.size > 0
    if r.height != len(capacity) - 1 + int(grouped):
        raise ValueError('tree does not match append layout')
    inspection = branches = 0
    tail = []
    if grouped:
        # The ordinary grouped writer repeats this full walk. Its verified
        # geometry lets us derive the rest without rereading any branch.
        shape = check_layout_strict(pack, expected_package, pin, max_nodes=8192, max_edges=max_edges)
        if layout not in shape.compatible:
            raise ValueError('tree does not match append layout')
        inspection, branches = shape.edges, shape.branches
        tail.append(1)

    key, size = r.root, r.size
    leaf_reads = leaf_bytes = 0
    remaining = max_edges
    for h in reversed(range(len(capacity))):
        if size == capacity[h]:
            break
        if h == 0:
            leaf_reads, leaf_bytes = 1, size
            break
        width = capacity[h-1]
        if grouped:
            tail.append((size + width - 1) // width)
            size = (size - 1) % width + 1
        else:
            # Ordinary stream/paged append examines only incomplete ancestors.
            # A completed sibling may have nonstandard internal geometry.
            if remaining == 0:
                raise ValueError('layout edge limit')
            children = pack._block(key, size, h, branch_guard=lambda raw: _guard_branch(raw, remaining))
            if any(n != width for _, n in children[:-1]) or children[-1][1] > width:
                raise ValueError('tree does not match append layout')
            tail.append(len(children))
            remaining -= len(children)
            key, size = children[-1]
    return AppendEstimate(pack.id, pin, r.root, r.size, r.height, layout, length, r.size + length,
                          branches if grouped else len(tail), inspection if grouped else sum(tail),
                          inspection, branches, tuple(tail), leaf_reads, leaf_bytes)
