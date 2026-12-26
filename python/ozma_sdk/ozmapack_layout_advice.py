# SPDX-License-Identifier: MIT
"""Read-only comparison of one caller-defined trace on a stable local catalog."""

from dataclasses import dataclass

from .ozmapack import _LAYOUTS, _require
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest
from .ozmapack_layout_comparison import LayoutComparison, compare_layouts
from .ozmapack_relayout_estimate import AlignedFootprint, estimate_aligned_relayout


@dataclass(frozen=True)
class TraceMeasurement:
    package_id: str
    catalog_head: str
    pin: Pin
    layout: str
    target_root: str
    trace: str  # caller's digest of the trace and measurement protocol
    volume: tuple | None  # (alignment, serial, committed end), None for compact
    scan_calls: int | None
    edit_bytes: int | None  # incremental retained raw block bytes, excluding conversion


@dataclass(frozen=True)
class AdviceRow:
    measurement: TraceMeasurement
    footprint: AlignedFootprint | None
    value: int
    excluded_by: tuple


@dataclass(frozen=True)
class LayoutAdvice:
    outcome: str
    selected: str | None
    tied: tuple
    reason: str | None
    trace: str
    objective: str
    comparison: LayoutComparison | None
    rows: tuple
    authority: str = 'none'


def _count(n):
    _require(type(n) is int and 0 <= n < 2**63, 'invalid count')


def advise_layout(pack, expected_package, pin, *, expected_head, layouts, trace, measurements,
                  objective, max_scan_calls, max_conversion_bytes, max_new_bytes, max_gap_bytes,
                  max_bytes, max_blocks, max_operations, minimum_savings=None):
    """Minimize an explicit metric subject to inclusive ceilings. Never edit.

    Supply the current layout among the candidates. Both measurements are
    required per target. max_gap_bytes=None omits the gap constraint.
    minimum_savings=None omits the floor. An explicit floor is inclusive,
    in objective units, and applies only to a feasible current layout.
    Traversal budgets cover comparison plus any fresh aligned estimates.
    """
    _digest(trace)
    _digest(expected_head)
    _require(type(expected_package) is str and expected_package == pack.id, 'wrong package')
    _require(type(pin) is Pin, 'invalid pin')
    _digest(pin.generation)
    _digest(pin.revision)
    _require(pin.generation == expected_head, 'stale pin')
    _require(type(objective) is str and objective in ('scan_calls', 'edit_bytes', 'retained_bytes'),
             'invalid objective')
    for n in (max_scan_calls, max_conversion_bytes, max_new_bytes):
        _count(n)
    if max_gap_bytes is not None:
        _count(max_gap_bytes)
    if minimum_savings is not None:
        _count(minimum_savings)
    _require(type(layouts) in (list, tuple) and 1 <= len(layouts) <= len(_LAYOUTS), 'invalid layouts')
    layouts = tuple(layouts)
    _require(all(type(x) is str and x in _LAYOUTS for x in layouts) and len(set(layouts)) == len(layouts),
             'invalid layouts')
    _require(type(measurements) in (list, tuple) and len(measurements) <= len(layouts), 'invalid measurements')
    db, volume = pack.db, pack.volume

    def snapshot():
        _require(pack.db is db and pack.volume is volume and not db.in_transaction and pack.blocks is None
                 and (volume is None or volume.provider is None), 'committed local package required')
        _require(pack.id == expected_package and pack.head == expected_head, 'stale catalog head')
        identity = None
        if volume:
            identity = volume.alignment, volume.serial, volume.end
            latest = volume.latest()
            _require((latest[1], latest[0], latest[4]) == identity and latest[5] == expected_head,
                     'stale volume; reopen')
        return identity, db.execute('PRAGMA data_version').fetchone(), db.total_changes

    initial = snapshot()
    supplied = {}
    for m in tuple(measurements):
        _require(type(m) is TraceMeasurement and type(m.layout) is str and m.layout in layouts
                 and m.layout not in supplied, 'unexpected or duplicate measurement')
        _digest(m.target_root)
        _digest(m.trace)
        _digest(m.catalog_head)
        _require(type(m.package_id) is str and type(m.pin) is Pin
                 and all(type(x) is str for x in (m.pin.resource, m.pin.representation,
                                                 m.pin.generation, m.pin.revision))
                 and (m.package_id, m.catalog_head, m.pin, m.trace) == (expected_package, expected_head, pin, trace),
                 'measurement identity mismatch')
        _require(m.volume is None or (type(m.volume) is tuple and len(m.volume) == 3
                                      and all(type(v) is int for v in m.volume)), 'invalid volume identity')
        _require(m.volume == initial[0], 'measurement volume mismatch')
        for n in (m.scan_calls, m.edit_bytes):
            if n is not None:
                _count(n)
        supplied[m.layout] = m

    def finish(outcome, *, reason=None, selected=None, tied=(), comparison=None, rows=()):
        _require(snapshot() == initial, 'catalog changed during advice')
        return LayoutAdvice(outcome, selected, tied, reason, trace, objective, comparison, tuple(rows))

    try:
        report = compare_layouts(pack, expected_package, pin, expected_head=expected_head, layouts=layouts,
                                 max_bytes=max_bytes, max_blocks=max_blocks, max_operations=max_operations)
    except ValueError as exc:
        if str(exc) not in ('comparison byte limit', 'estimate block limit', 'estimate operation limit'):
            raise
        return finish('insufficient_evidence', reason=str(exc))
    _require(sum(o.estimate.unchanged for o in report.options) == 1, 'include current canonical layout')
    for option in report.options:
        e = option.estimate
        if e.layout in supplied:
            _require(supplied[e.layout].target_root == e.root, 'measurement target mismatch')
    if len(supplied) != len(layouts) or any(m.scan_calls is None or m.edit_bytes is None for m in supplied.values()):
        return finish('insufficient_evidence', reason='missing trace measurements')
    if max_gap_bytes is not None:
        if volume is None:
            return finish('insufficient_evidence', reason='aligned footprint unavailable')
        if (2*report.total_input_bytes > max_bytes or 2*report.total_output_blocks > max_blocks
                or 2*report.total_operations > max_operations):
            return finish('insufficient_evidence', reason='insufficient footprint budget')

    rows = []
    for option in report.options:
        e = option.estimate
        m = supplied[e.layout]
        footprint = None
        costs = [('scan_calls', m.scan_calls, max_scan_calls),
                 ('conversion_bytes', 0 if e.unchanged else e.logical_bytes, max_conversion_bytes),
                 ('new_bytes', e.new_bytes, max_new_bytes)]
        if max_gap_bytes is not None:
            footprint = estimate_aligned_relayout(pack, expected_package, pin, layout=e.layout,
                                                  max_bytes=e.logical_bytes, max_blocks=e.output_blocks,
                                                  max_operations=e.operations)
            _require(footprint.estimate == e and (footprint.alignment, footprint.serial,
                     footprint.committed_end) == initial[0], 'inconsistent footprint')
            costs.append(('gap_bytes', footprint.block_gaps + footprint.catalog_padding, max_gap_bytes))
        value = {'scan_calls': m.scan_calls, 'edit_bytes': m.edit_bytes,
                 'retained_bytes': e.new_bytes + m.edit_bytes}[objective]
        rows.append(AdviceRow(m, footprint, value, tuple(name for name, n, cap in costs if n > cap)))
    eligible = [row for row in rows if not row.excluded_by]
    if not eligible:
        return finish('infeasible', comparison=report, rows=rows)
    best = min(row.value for row in eligible)
    winners = tuple(row.measurement.layout for row in eligible if row.value == best)
    if len(winners) != 1:
        return finish('tied', tied=winners, comparison=report, rows=rows)
    current = next(o.estimate.layout for o in report.options if o.estimate.unchanged)
    if minimum_savings is not None and winners[0] != current:
        incumbent = next(row for row in rows if row.measurement.layout == current)
        if incumbent.excluded_by:
            return finish('alternative', selected=winners[0], reason='current layout infeasible',
                          comparison=report, rows=rows)
        if incumbent.value - best < minimum_savings:
            return finish('keep', selected=current, reason='below minimum savings',
                          comparison=report, rows=rows)
        return finish('alternative', selected=winners[0], reason='minimum savings met',
                      comparison=report, rows=rows)
    return finish('keep' if winners[0] == current else 'alternative', selected=winners[0],
                  comparison=report, rows=rows)
