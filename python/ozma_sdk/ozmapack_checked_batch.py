# SPDX-License-Identifier: MIT
"""Explicitly authorized, single-workspace local relayouts."""

from dataclasses import dataclass

from .ozmapack import Resource, _LAYOUTS, _hash, _id, _json, _require
from .ozmapack_batch_relayout import BatchRelayout, estimate_batch_relayout
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest


@dataclass(frozen=True)
class CheckedBatch:
    estimate: BatchRelayout
    head: str
    pins: tuple  # request order, including unchanged bindings
    committed: bool


def checked_batch_relayout(pack, expected_package, requests, *, expected_head, authorize,
                           max_bytes, max_blocks, max_operations, max_new_bytes, evidence=None,
                           max_file_bytes=None):
    """Estimate afresh and commit changed bindings in one owned workspace.

    authorize(package_id, head, requests) must explicitly approve the whole
    frozen selection before estimation and again before workspace entry.
    max_file_bytes caps the aligned workspace, including its final catalog.
    An unchanged selection opens no workspace and does not check existing EOF.
    Use a trusted stable local package and exclusive handle. No retries.
    """
    _require(type(expected_package) is str and expected_package == pack.id, 'wrong package')
    _digest(expected_head)
    _require(type(requests) in (tuple, list) and 1 <= len(requests) <= 128, 'invalid request count')
    requests = tuple(requests)
    for pair in requests:
        _require(type(pair) is tuple and len(pair) == 2, 'expected (pin, layout)')
        pin, layout = pair
        _require(type(pin) is Pin, 'invalid pin')
        _digest(pin.generation)
        _digest(pin.revision)
        _require(pin.generation == expected_head, 'stale pin')
        for label in (pin.resource, pin.representation):
            _require(type(label) is str and len(label) <= 4096, 'invalid binding')
            _id(label)
        _require(type(layout) is str and layout in _LAYOUTS, 'unknown OzmaPack layout')
    db, volume = pack.db, pack.volume

    def snapshot(locked=False):
        _require(pack.writable and pack.db is db and db.in_transaction == locked
                 and (locked or getattr(pack, '_batch', None) is None)
                 and pack.volume is volume and pack.blocks is None and getattr(pack, '_thin_cache', None) is None
                 and (volume is None or volume.provider is None), 'idle writable local package required')
        _require(pack.id == expected_package and db.execute('SELECT id FROM package LIMIT 2').fetchall()
                 == [(expected_package,)], 'wrong package')
        _require(pack.head == expected_head, 'stale generation')
        if volume:
            _require(volume.head == expected_head and volume.latest()[0] == volume.serial, 'stale volume; reopen')
        return db.execute('PRAGMA data_version').fetchone(), db.total_changes

    def approval():
        if authorize(expected_package, expected_head, requests) is not True:
            raise PermissionError('batch relayout denied')

    pack._validate_file_limit(max_file_bytes)
    initial = snapshot()
    approval()
    _require(snapshot() == initial, 'catalog changed before estimate')
    report = estimate_batch_relayout(pack, expected_package, requests, expected_head=expected_head,
                                     max_bytes=max_bytes, max_blocks=max_blocks,
                                     max_operations=max_operations, max_new_bytes=max_new_bytes)
    _require(report.package_id == expected_package and report.catalog_head == expected_head
             and tuple((i.estimate.pin, i.estimate.layout) for i in report.items) == requests,
             'estimate selection mismatch')
    changed = any(not i.estimate.unchanged for i in report.items)
    if changed:
        approval()
    _require(snapshot() == initial, 'catalog changed during estimate')
    if not changed:
        return CheckedBatch(report, expected_head, tuple(pin for pin, _ in requests), False)

    with pack.workspace(expected=expected_head, evidence=evidence, max_file_bytes=max_file_bytes) as writer:
        writer._active()
        _require(writer.pack is pack and writer.base == expected_head and snapshot(True) == initial,
                 'catalog changed before relayout')
        targets = {}
        for item in report.items:
            e = item.estimate
            pin = e.pin
            binding = pin.resource, pin.representation
            r = pack.resolve(*binding)
            _require((r.resource_id, r.representation_id, r.revision, r.kind, r.size)
                     == (*binding, pin.revision, 'bytes', e.logical_bytes), 'changed source binding')
            _require(e.unchanged == ((r.root, r.height) == (e.root, e.height)), 'changed source tree')
            targets[binding] = _hash(['revision', *binding, r.kind, _json(r.metadata), e.root, r.size, e.height])

        pending = {}
        for item in report.items:
            e = item.estimate
            pin = e.pin
            binding = pin.resource, pin.representation
            if e.unchanged:
                _require(targets[binding] == pin.revision, 'unchanged revision mismatch')
                continue
            rev = writer.relayout(pin.resource, rep=pin.representation, expected=pin.revision,
                                  layout=e.layout, max_bytes=e.logical_bytes)
            _require(rev == targets[binding], 'estimated revision mismatch')
            staged = Resource(pack, rev)
            _require((staged.resource_id, staged.representation_id, staged.kind, staged.root,
                      staged.size, staged.height) == (*binding, 'bytes', e.root, e.logical_bytes, e.height),
                     'estimated tree mismatch')
            pending[binding] = (pin.revision, rev)
        _require({k: v[:2] for k, v in writer.pending.items()} == pending, 'unexpected staged bindings')
    pins = tuple(Pin(writer.generation, key, rep, rev) for (key, rep), rev in targets.items())
    return CheckedBatch(report, writer.generation, pins, True)
