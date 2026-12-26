# SPDX-License-Identifier: MIT
"""Read-only prediction against one trusted, stable, local OzmaPack catalog."""

from dataclasses import dataclass

from .ozmapack import Resource, _LAYOUTS, _TreeBuilder, _block_record, _id, _require
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest


@dataclass(frozen=True)
class RelayoutEstimate:
    package_id: str
    catalog_head: str
    pin: Pin
    layout: str
    logical_bytes: int
    root: str
    height: int
    unchanged: bool
    output_blocks: int
    output_bytes: int
    new_blocks: int
    new_bytes: int
    source_reads: int
    emissions: int
    operations: int


class _Estimate(_TreeBuilder):
    def __init__(self, pack, max_blocks, max_operations):
        self.pack = pack
        self.db = pack.db
        self.max_blocks = max_blocks
        self.max_operations = max_operations
        self.seen = set()
        self.output_bytes = self.new_blocks = self.new_bytes = 0
        self.source_reads = self.emissions = self.operations = 0

    def _charge(self):
        _require(self.operations < self.max_operations, 'estimate operation limit')
        self.operations += 1

    def _block(self, key, size, height, *, requested=None):
        # Resource.read traverses through this facade, including repeated slots.
        self._charge()
        self.source_reads += 1
        return self.pack._block(key, size, height, requested=requested)

    def _store(self, data, children=None, physical=None):
        self._charge()
        self.emissions += 1
        key, size, raw = _block_record(data, children)
        if key not in self.seen:
            _require(len(self.seen) < self.max_blocks, 'estimate block limit')
            self._charge()
            self.seen.add(key)
            self.output_bytes += len(raw)
            try:
                existing = self.pack.block(key)
            except KeyError:
                self._distinct(key, len(raw), True)
            else:
                _require(existing == raw, 'corrupt existing block')
                self._distinct(key, len(raw), False)
        return key, size

    def _distinct(self, key, length, missing):
        if missing:
            self._new_block(length)

    def _new_block(self, length):
        self.new_blocks += 1
        self.new_bytes += length


@dataclass(frozen=True)
class AlignedFootprint:
    estimate: RelayoutEstimate
    serial: int
    alignment: int
    committed_end: int
    block_gaps: int
    block_end: int
    catalog_padding: int
    catalog_start: int | None  # None for unchanged binding: no publication


class _AlignedEstimate(_Estimate):
    def __init__(self, pack, max_blocks, max_operations):
        super().__init__(pack, max_blocks, max_operations)
        self.alignment = pack.volume.alignment
        self.end = pack.volume.end

    def _new_block(self, length):
        from .ozmapack_disk import _aligned

        super()._new_block(length)
        self.end = _aligned(self.end, self.alignment) + length


def estimate_aligned_relayout(pack, expected_package, pin, *, layout, max_bytes, max_blocks, max_operations):
    """Predict offsets for a sole current-head relayout on a stable local aligned volume.

    Starts at the committed end, like Volume.begin. No catalog length, final
    file size, physical allocation or write authorization is predicted.
    """
    from .ozmapack_disk import _aligned

    volume = pack.volume
    _require(volume is not None and volume.provider is None and pack.blocks is None
             and not pack.db.in_transaction, 'idle local aligned package required')
    _require(type(pin) is Pin, 'invalid pin')
    _digest(pin.generation)
    _require(pin.generation == pack.head == volume.head, 'stale generation')
    serial, base, alignment = volume.serial, volume.end, volume.alignment
    sink = _AlignedEstimate(pack, max_blocks, max_operations)
    result = _estimate(pack, expected_package, pin, layout, max_bytes, max_blocks, max_operations, sink)
    latest = volume.latest()
    _require(pack.volume is volume and result.catalog_head == pin.generation
             and (latest[0], latest[1], latest[4], latest[5]) == (serial, alignment, base, pin.generation),
             'stale volume; reopen')
    start = None if result.unchanged else _aligned(sink.end, alignment)
    gaps = sink.end - base - result.new_bytes
    return AlignedFootprint(result, serial, alignment, base, gaps, sink.end,
                            0 if start is None else start - sink.end, start)


def estimate_relayout(pack, expected_package, pin, *, layout, max_bytes, max_blocks, max_operations):
    """Predict distinct target and newly retained raw block payloads at this catalog head.

    Historical pins use the current catalog's complete reuse set. An unchanged
    tree is reported even though the writer would refuse an unchanged binding.
    No physical allocation, publication or permission to edit is implied.
    """
    return _estimate(pack, expected_package, pin, layout, max_bytes, max_blocks, max_operations, None)


def _estimate(pack, expected_package, pin, layout, max_bytes, max_blocks, max_operations, sink):
    _require(type(expected_package) is str and expected_package == pack.id, 'wrong package')
    _require(type(pin) is Pin, 'invalid pin')
    _digest(pin.generation)
    _digest(pin.revision)
    for label in (pin.resource, pin.representation):
        _require(type(label) is str and len(label) <= 4096, 'invalid binding')
        _id(label)
    _require(type(layout) is str and layout in _LAYOUTS, 'unknown OzmaPack layout')
    for limit, cap in ((max_bytes, 128 * 1024**2), (max_blocks, 32768), (max_operations, 262144)):
        _require(type(limit) is int and 0 <= limit <= cap, 'invalid estimate limit')
    _require(not pack.db.in_transaction and pack.blocks is None
             and (pack.volume is None or pack.volume.provider is None), 'committed local package required')
    head = pack.head
    version = pack.db.execute('PRAGMA data_version').fetchone(), pack.db.total_changes
    if pack.volume:
        _require(pack.volume.latest()[0] == pack.volume.serial, 'stale volume; reopen')
    r = pack.resolve(pin.resource, pin.representation, at=pin.generation)
    _require(r.revision == pin.revision, 'revision mismatch')
    _require(r.kind == 'bytes', 'relayout requires plain bytes')
    _require(r.size <= max_bytes, 'logical byte limit exceeded')
    _require(r.size, 'empty resource has no layout')
    if sink is None:
        sink = _Estimate(pack, max_blocks, max_operations)
    with Resource(sink, pin.revision).open() as source:
        root, size, height = sink._tree(source, layout=layout)
    _require(size == r.size, 'incomplete relayout')
    _require(pack.head == head and version == (pack.db.execute('PRAGMA data_version').fetchone(),
                                              pack.db.total_changes), 'catalog changed during estimate')
    if pack.volume:
        _require(pack.volume.latest()[0] == pack.volume.serial, 'stale volume; reopen')
    return RelayoutEstimate(pack.id, head, pin, layout, size, root, height,
                            (root, height) == (r.root, r.height), len(sink.seen), sink.output_bytes,
                            sink.new_blocks, sink.new_bytes, sink.source_reads, sink.emissions, sink.operations)
