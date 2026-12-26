# SPDX-License-Identifier: MIT
"""Read-only ordered relayout estimates for distinct bindings at one head."""

from dataclasses import dataclass

from .ozmapack import _LAYOUTS, _id, _require
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest
from .ozmapack_relayout_estimate import RelayoutEstimate, _Estimate, _estimate


@dataclass(frozen=True)
class BatchItem:
    estimate: RelayoutEstimate  # standalone against the original catalog
    stored_blocks: int
    stored_bytes: int
    earlier_blocks: int  # absent from catalog, introduced by an earlier target
    earlier_bytes: int
    added_blocks: int
    added_bytes: int


@dataclass(frozen=True)
class BatchRelayout:
    package_id: str
    catalog_head: str
    items: tuple  # BatchItem in request order
    logical_bytes: int  # estimator input, including unchanged targets
    conversion_bytes: int  # omit unchanged targets when writing
    output_blocks: int  # union, including blocks already stored
    output_bytes: int
    new_blocks: int
    new_bytes: int
    operations: int


@dataclass(frozen=True)
class BlockPlacement:
    item_index: int
    digest: str
    gap: int
    start: int
    length: int


@dataclass(frozen=True)
class AlignedBatchFootprint:
    batch: BatchRelayout
    serial: int
    alignment: int
    committed_end: int
    placements: tuple  # BlockPlacement in first-write order
    block_gaps: int
    block_end: int  # exclusive
    catalog_padding: int
    catalog_start: int | None  # None when every binding is unchanged


class _Union:
    def __init__(self, max_blocks, max_new_bytes):
        self.max_blocks = max_blocks
        self.max_new_bytes = max_new_bytes
        self.keys = set()
        self.output_bytes = self.new_blocks = self.new_bytes = 0

    def add(self, key, length, missing):
        if key in self.keys:
            return
        _require(len(self.keys) < self.max_blocks, 'batch block limit')
        if missing:
            _require(self.new_bytes + length <= self.max_new_bytes, 'batch new byte limit')
            self.new_blocks += 1
            self.new_bytes += length
        self.keys.add(key)
        self.output_bytes += length
        if missing:
            self._placed(key, length)

    def _placed(self, key, length):
        pass


class _AlignedUnion(_Union):
    def __init__(self, max_blocks, max_new_bytes, volume):
        super().__init__(max_blocks, max_new_bytes)
        self.alignment = volume.alignment
        self.end = volume.end
        self.placements = []

    def _placed(self, key, length):
        from .ozmapack_disk import _aligned

        start = _aligned(self.end, self.alignment)
        self.placements.append(BlockPlacement(self.item_index, key, start-self.end, start, length))
        self.end = start + length


class _BatchSink(_Estimate):
    def __init__(self, pack, union, remaining):
        super().__init__(pack, union.max_blocks, remaining)
        self.union = union

    def _distinct(self, key, length, missing):
        self.union.add(key, length, missing)
        super()._distinct(key, length, missing)


def estimate_batch_relayout(pack, expected_package, requests, *, expected_head, max_bytes,
                            max_blocks, max_operations, max_new_bytes):
    """Estimate one explicit sequence of (Pin, layout) pairs, or raise without a partial result.

    Use an idle, exclusive handle to a trusted stable local catalog. Counts
    distinct target payloads, not physical allocation or publication costs.
    """
    return _batch(pack, expected_package, requests, expected_head, max_bytes, max_blocks,
                  max_operations, max_new_bytes, None)


def estimate_aligned_batch_relayout(pack, expected_package, requests, *, expected_head, max_bytes,
                                    max_blocks, max_operations, max_new_bytes):
    """Estimate offsets for one ordered local aligned batch, skipping unchanged bindings.

    Use the same limits and stable handle as estimate_batch_relayout. Estimates
    end at the catalog boundary; no publication or allocation is predicted.
    """
    from .ozmapack_disk import _aligned

    volume = pack.volume
    _require(volume is not None and volume.provider is None and pack.blocks is None
             and not pack.db.in_transaction, 'idle local aligned package required')
    serial, base, alignment = volume.serial, volume.end, volume.alignment
    union = _AlignedUnion(max_blocks, max_new_bytes, volume)
    batch = _batch(pack, expected_package, requests, expected_head, max_bytes, max_blocks,
                   max_operations, max_new_bytes, union)
    latest = volume.latest()
    _require(pack.volume is volume and (latest[0], latest[1], latest[4], latest[5])
             == (serial, alignment, base, expected_head), 'stale volume; reopen')
    start = _aligned(union.end, alignment) if batch.conversion_bytes else None
    return AlignedBatchFootprint(batch, serial, alignment, base, tuple(union.placements),
                                 union.end-base-batch.new_bytes, union.end,
                                 0 if start is None else start-union.end, start)


def _batch(pack, expected_package, requests, expected_head, max_bytes, max_blocks,
           max_operations, max_new_bytes, union):
    _require(type(expected_package) is str and pack.id == expected_package, 'wrong package')
    _digest(expected_head)
    _require(type(requests) in (list, tuple) and 1 <= len(requests) <= 128, 'invalid request count')
    requests = tuple(requests)
    for n, cap in ((max_bytes, 128 * 1024**2), (max_blocks, 32768),
                   (max_operations, 262144), (max_new_bytes, 128 * 1024**2)):
        _require(type(n) is int and 0 <= n <= cap, 'invalid batch limit')
    db, volume = pack.db, pack.volume

    def snapshot():
        _require(pack.db is db and pack.volume is volume and not db.in_transaction and pack.blocks is None
                 and (volume is None or volume.provider is None), 'committed local package required')
        _require(pack.id == expected_package and pack.head == expected_head, 'stale catalog head')
        if volume:
            _require(volume.latest()[0] == volume.serial, 'stale volume; reopen')
        return db.execute('PRAGMA data_version').fetchone(), db.total_changes

    initial = snapshot()
    bindings = set()
    logical = 0
    for pair in requests:
        _require(type(pair) is tuple and len(pair) == 2, 'expected (pin, layout)')
        pin, layout = pair
        _require(type(pin) is Pin, 'invalid pin')
        _digest(pin.generation)
        _digest(pin.revision)
        _require(pin.generation == expected_head, 'stale pin')
        _require(type(layout) is str and layout in _LAYOUTS, 'unknown OzmaPack layout')
        binding = pin.resource, pin.representation
        for name in binding:
            _require(type(name) is str and len(name) <= 4096, 'invalid binding')
            _id(name)
        _require(binding not in bindings, 'duplicate binding')
        bindings.add(binding)
        source = pack.resolve(*binding, at=expected_head)
        _require(source.revision == pin.revision, 'revision mismatch')
        _require(source.kind == 'bytes' and source.size > 0, 'nonempty plain bytes required')
        logical += source.size
        _require(logical <= max_bytes, 'batch logical byte limit')

    if union is None:
        union = _Union(max_blocks, max_new_bytes)
    rows = []
    operations = conversion = 0
    for pin, layout in requests:
        union.item_index = len(rows)
        prior_count, prior_bytes = union.new_blocks, union.new_bytes
        remaining = max_operations - operations
        sink = _BatchSink(pack, union, remaining)
        e = _estimate(pack, expected_package, pin, layout, max_bytes, max_blocks, remaining, sink)
        _require(snapshot() == initial and e.catalog_head == expected_head, 'catalog changed during batch')
        added = union.new_blocks - prior_count
        payload = union.new_bytes - prior_bytes
        rows.append(BatchItem(e, e.output_blocks-e.new_blocks, e.output_bytes-e.new_bytes,
                              e.new_blocks-added, e.new_bytes-payload, added, payload))
        operations += e.operations
        if not e.unchanged:
            conversion += e.logical_bytes
    return BatchRelayout(expected_package, expected_head, tuple(rows), logical, conversion,
                         len(union.keys), union.output_bytes, union.new_blocks, union.new_bytes, operations)
