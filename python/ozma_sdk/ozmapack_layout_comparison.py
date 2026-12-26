# SPDX-License-Identifier: MIT
"""Compare explicitly selected relayouts against one stable local catalog."""

from dataclasses import dataclass

from .ozmapack import _LAYOUTS, _id, _require
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest
from .ozmapack_relayout_estimate import RelayoutEstimate, estimate_relayout


@dataclass(frozen=True)
class LayoutOption:
    estimate: RelayoutEstimate
    reused_blocks: int
    reused_bytes: int


@dataclass(frozen=True)
class LayoutComparison:
    package_id: str
    catalog_head: str
    pin: Pin
    source_root: str
    source_height: int
    logical_bytes: int
    options: tuple  # LayoutOption in caller order
    total_input_bytes: int
    total_output_blocks: int
    total_operations: int


def compare_layouts(pack, expected_package, pin, *, expected_head, layouts,
                    max_bytes, max_blocks, max_operations):
    """Return all requested estimates or raise. Limits apply to the whole comparison.

    Use a trusted stable local package and exclusive handle. A historical pin
    is evaluated against the reuse set at expected_head. No ranking or writes.
    """
    _require(type(expected_package) is str and pack.id == expected_package, 'wrong package')
    _digest(expected_head)
    _require(type(pin) is Pin, 'invalid pin')
    _digest(pin.generation)
    _digest(pin.revision)
    for label in (pin.resource, pin.representation):
        _require(type(label) is str and len(label) <= 4096, 'invalid binding')
        _id(label)
    _require(type(layouts) in (list, tuple) and 1 <= len(layouts) <= len(_LAYOUTS), 'invalid layouts')
    layouts = tuple(layouts)
    _require(all(type(x) is str and x in _LAYOUTS for x in layouts), 'unknown OzmaPack layout')
    _require(len(set(layouts)) == len(layouts), 'duplicate layout')
    for limit, cap in ((max_bytes, 128 * 1024**2), (max_blocks, 32768), (max_operations, 262144)):
        _require(type(limit) is int and 0 <= limit <= cap, 'invalid comparison limit')

    db, volume = pack.db, pack.volume

    def snapshot():
        _require(pack.db is db and pack.volume is volume and not db.in_transaction and pack.blocks is None
                 and (volume is None or volume.provider is None), 'committed local package required')
        _require(pack.id == expected_package and pack.head == expected_head, 'stale catalog head')
        if volume:
            _require(volume.latest()[0] == volume.serial, 'stale volume; reopen')
        return db.execute('PRAGMA data_version').fetchone(), db.total_changes

    version = snapshot()
    source = pack.resolve(pin.resource, pin.representation, at=pin.generation)
    _require(source.revision == pin.revision, 'revision mismatch')
    _require(source.kind == 'bytes', 'relayout requires plain bytes')
    _require(source.size, 'empty resource has no layout')
    total = source.size * len(layouts)
    _require(total <= max_bytes, 'comparison byte limit')
    options = []
    blocks = operations = 0
    for layout in layouts:
        item = estimate_relayout(pack, expected_package, pin, layout=layout, max_bytes=source.size,
                                 max_blocks=max_blocks-blocks, max_operations=max_operations-operations)
        _require(snapshot() == version and item.catalog_head == expected_head
                 and item.package_id == expected_package and item.pin == pin
                 and item.layout == layout and item.logical_bytes == source.size,
                 'catalog changed during comparison')
        blocks += item.output_blocks
        operations += item.operations
        options.append(LayoutOption(item, item.output_blocks-item.new_blocks, item.output_bytes-item.new_bytes))
    return LayoutComparison(expected_package, expected_head, pin, source.root, source.height,
                            source.size, tuple(options), total, blocks, operations)
