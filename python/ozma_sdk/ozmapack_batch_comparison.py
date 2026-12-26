# SPDX-License-Identifier: MIT
"""Bounded comparison of supplied, caller-measured layout batches."""

from dataclasses import dataclass, fields

from .ozmapack import CHUNK, _LAYOUTS, _id, _require
from .ozmapack_batch_relayout import BatchRelayout, estimate_batch_relayout
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest


@dataclass(frozen=True)
class Context:
    package_id: str
    head: str
    pins: tuple  # ordered Pin values
    trace: str
    permissions: str
    protection: str
    cache: str
    capacity: int


@dataclass(frozen=True)
class Costs:
    retained: int  # raw retained block bytes including history
    cold_calls: int
    cold_bytes: int
    warm_calls: int
    warm_bytes: int
    peak: int  # measured peak resident leaf bytes


@dataclass(frozen=True)
class Measurement:
    context: Context
    layouts: tuple
    roots: tuple  # after conversion, before workload edits
    costs: Costs | None  # None for incomplete observation


@dataclass(frozen=True)
class Row:
    measurement: Measurement
    estimate: BatchRelayout
    excluded_by: tuple


@dataclass(frozen=True)
class Comparison:
    context: Context
    ceilings: tuple
    outcome: str
    rows: tuple
    frontier: tuple  # eligible nondominated Row values, in caller order
    reason: str | None
    authority: str = 'none'


_AXES = tuple(field.name for field in fields(Costs))


def _count(n):
    _require(type(n) is int and 0 <= n < 2**63, 'invalid count')


def _context(c):
    _require(type(c) is Context and type(c.package_id) is str, 'invalid context')
    _id(c.package_id)
    for value in (c.head, c.trace, c.permissions, c.protection, c.cache):
        _digest(value)
    _count(c.capacity)
    _require(type(c.pins) is tuple and 1 <= len(c.pins) <= 128, 'invalid pins')
    bindings = set()
    for pin in c.pins:
        _require(type(pin) is Pin, 'invalid pin')
        _digest(pin.generation)
        _digest(pin.revision)
        _require(pin.generation == c.head, 'stale pin')
        binding = pin.resource, pin.representation
        for name in binding:
            _require(type(name) is str and len(name) <= 4096, 'invalid binding')
            _id(name)
        _require(binding not in bindings, 'duplicate binding')
        bindings.add(binding)


def _layouts(value, n):
    _require(type(value) is tuple and len(value) == n
             and all(type(x) is str and x in _LAYOUTS for x in value), 'invalid layout tuple')


def _dominates(a, b):
    return a != b and all(getattr(a, k) <= getattr(b, k) for k in _AXES)


def _traffic(c, capacity):
    _require(0 < c.cold_calls <= c.cold_bytes <= CHUNK*c.cold_calls
             and c.warm_calls <= c.cold_calls and c.warm_calls <= c.warm_bytes <= CHUNK*c.warm_calls
             and c.cold_calls-c.warm_calls <= c.cold_bytes-c.warm_bytes
             <= min(CHUNK, c.peak)*(c.cold_calls-c.warm_calls)
             and c.peak <= min(capacity, c.cold_bytes),
             'inconsistent measured traffic')


def compare_batches(pack, context, *, alternatives, measurements, ceilings,
                    max_bytes, max_blocks, max_operations, max_new_bytes):
    """Minimize all six measured axes on one explicit local selection.

    Supply a dict of inclusive ceilings ({} for none). Traversal budgets are
    cumulative across alternatives. Only complete comparisons have rows.
    """
    _context(context)
    _require(type(alternatives) in (list, tuple) and 1 <= len(alternatives) <= 128, 'invalid alternatives')
    choices = tuple(alternatives)
    for layouts in choices:
        _layouts(layouts, len(context.pins))
    declared = set(choices)
    _require(len(declared) == len(choices), 'duplicate alternative')
    _require(type(ceilings) is dict and len(ceilings) <= len(_AXES), 'invalid ceilings')
    limits = tuple(ceilings.items())
    for axis, value in limits:
        _require(type(axis) is str and axis in _AXES, 'unknown ceiling')
        _count(value)
    for n, cap in ((max_bytes, 128*1024**2), (max_blocks, 32768),
                   (max_operations, 262144), (max_new_bytes, 128*1024**2)):
        _require(type(n) is int and 0 <= n <= cap, 'invalid comparison limit')
    _require(type(measurements) in (list, tuple) and len(measurements) <= len(choices), 'invalid measurements')
    observed = {}
    for m in tuple(measurements):
        _require(type(m) is Measurement, 'invalid measurement')
        _context(m.context)
        _require(m.context == context, 'measurement context mismatch')
        _layouts(m.layouts, len(context.pins))
        _require(m.layouts in declared and m.layouts not in observed, 'unexpected or duplicate measurement')
        _require(type(m.roots) is tuple and len(m.roots) == len(context.pins), 'invalid roots')
        for root in m.roots:
            _digest(root)
        observed[m.layouts] = m
        c = m.costs
        if c is not None:
            _require(type(c) is Costs, 'invalid costs')
            for axis in _AXES:
                _count(getattr(c, axis))
            _traffic(c, context.capacity)

    db, volume = pack.db, pack.volume

    def snapshot():
        _require(pack.db is db and pack.volume is volume and not db.in_transaction and pack.blocks is None
                 and (volume is None or volume.provider is None), 'committed local package required')
        _require(pack.id == context.package_id and pack.head == context.head, 'stale or wrong catalog')
        if volume:
            _require(volume.latest()[0] == volume.serial, 'stale volume; reopen')
        return db.execute('PRAGMA data_version').fetchone(), db.total_changes

    initial = snapshot()

    def finish(outcome, rows=(), frontier=(), reason=None):
        _require(snapshot() == initial, 'catalog changed during comparison')
        return Comparison(context, limits, outcome, tuple(rows), tuple(frontier), reason)

    rows = []
    for layouts in choices:
        try:
            batch = estimate_batch_relayout(pack, context.package_id, tuple(zip(context.pins, layouts)),
                expected_head=context.head, max_bytes=max_bytes, max_blocks=max_blocks,
                max_operations=max_operations, max_new_bytes=max_new_bytes)
        except ValueError as exc:
            if str(exc) not in ('batch logical byte limit', 'batch block limit', 'estimate block limit',
                                'estimate operation limit', 'batch new byte limit'):
                raise
            return finish('incomplete', reason=str(exc))
        _require(snapshot() == initial, 'catalog changed during comparison')
        max_bytes -= batch.logical_bytes
        max_blocks -= batch.output_blocks
        max_operations -= batch.operations
        max_new_bytes -= batch.new_bytes
        m = observed.get(layouts)
        if m is None:
            continue
        _require(m.roots == tuple(item.estimate.root for item in batch.items), 'measurement root mismatch')
        if m.costs is None:
            continue
        _require(m.costs.retained >= batch.output_bytes, 'inconsistent retained bytes')
        excluded = tuple(k for k, cap in limits if getattr(m.costs, k) > cap)
        rows.append(Row(m, batch, excluded))
    if len(rows) != len(choices):
        return finish('incomplete', reason='missing or incomplete measurement')
    eligible = [r for r in rows if not r.excluded_by]
    frontier = [r for r in eligible if not any(_dominates(other.measurement.costs, r.measurement.costs)
                                               for other in eligible)]
    return finish('complete' if eligible else 'infeasible', rows, frontier)
