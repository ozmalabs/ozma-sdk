# SPDX-License-Identifier: MIT
"""Read-only comparison of explicit cache contexts on one ordered batch selection."""
from dataclasses import dataclass, fields, replace

from .ozmapack import _require
from .ozmapack_batch_comparison import (Context, Costs, Measurement, _context, _count,
                                       _dominates, _layouts, _traffic, compare_batches)
from .ozmapack_layout import _digest


@dataclass(frozen=True)
class Trial:
    context: Context
    measurements: tuple


@dataclass(frozen=True)
class CacheComparison:
    contexts: tuple
    alternatives: tuple
    ceilings: tuple
    outcome: str
    rows: tuple
    frontier: tuple
    reason: str | None
    authority: str = 'none'

    @property
    def ties(self):
        """Equal six-axis frontier rows, distinct from incomparable tradeoffs."""
        groups = {}
        for row in self.frontier:
            groups.setdefault(row.measurement.costs, []).append(row)
        return tuple(tuple(group) for group in groups.values() if len(group) > 1)


def compare_cache_contexts(pack, *, contexts, alternatives, trials, ceilings,
                           max_bytes, max_blocks, max_operations, max_new_bytes):
    """Compare the full declared rectangle, requiring only cache identity to vary.

    Each Trial supplies the same layout order; no partial rankings or retries.
    A complete frontier may contain equal costs in different contexts. Callers
    attest to cache settings, coverage of historical grants and live checks.
    """
    return _compare(pack, contexts, alternatives, trials, ceilings, max_bytes, max_blocks,
                    max_operations, max_new_bytes, reuse=False)


def compare_cache_contexts_once(pack, *, contexts, alternatives, trials, ceilings,
                                max_bytes, max_blocks, max_operations, max_new_bytes):
    """Compare the same complete matrix, charging each ordered layout tuple once.

    Only the cache digest may vary. Estimates are fresh and local to this call;
    all measurements are checked and every cell retains its own exclusions.
    """
    return _compare(pack, contexts, alternatives, trials, ceilings, max_bytes, max_blocks,
                    max_operations, max_new_bytes, reuse=True)


def _compare(pack, contexts, alternatives, trials, ceilings, max_bytes, max_blocks,
             max_operations, max_new_bytes, *, reuse):
    _require(type(contexts) in (list, tuple) and 1 <= len(contexts) <= 128, 'invalid contexts')
    contexts = tuple(contexts)
    first = contexts[0]
    declared = {}
    for c in contexts:
        _context(c)
        _require(c == replace(first, cache=c.cache), 'different batch scope or capacity')
        _require(c.cache not in declared, 'duplicate cache context')
        declared[c.cache] = c
    _require(type(alternatives) in (list, tuple) and 1 <= len(alternatives) <= 128 and
             len(contexts) * len(alternatives) <= 512, 'invalid comparison size')
    choices = tuple(alternatives)
    for choice in choices:
        _layouts(choice, len(first.pins))
    _require(len(set(choices)) == len(choices), 'duplicate alternative')
    axes = tuple(f.name for f in fields(Costs))
    _require(type(ceilings) is dict and len(ceilings) <= len(axes), 'invalid ceilings')
    limits = ceilings.copy()
    for k, v in limits.items():
        _require(type(k) is str and k in axes, 'unknown ceiling')
        _count(v)
    for value, cap in ((max_bytes, 128*1024**2), (max_blocks, 32768),
                       (max_operations, 262144), (max_new_bytes, 128*1024**2)):
        _require(type(value) is int and 0 <= value <= cap, 'invalid comparison limit')

    _require(type(trials) in (list, tuple) and len(trials) <= len(contexts), 'invalid trials')
    supplied, invariant = {}, {}
    positions = {choice: i for i, choice in enumerate(choices)}
    missing = False
    for trial in tuple(trials):
        _require(type(trial) is Trial, 'invalid trial')
        c = trial.context
        _context(c)
        _require(declared.get(c.cache) == c and c.cache not in supplied, 'unexpected or duplicate trial')
        items = trial.measurements
        _require(type(items) is tuple and len(items) <= len(choices), 'invalid measurements')
        supplied[c.cache] = items
        missing |= len(items) != len(choices)
        previous = -1
        for m in items:
            _require(type(m) is Measurement, 'invalid measurement')
            _context(m.context)
            _require(m.context == c, 'measurement context mismatch')
            _layouts(m.layouts, len(first.pins))
            pos = positions.get(m.layouts, -1)
            _require(pos > previous, 'unexpected, duplicate or out-of-order alternative')
            previous = pos
            _require(type(m.roots) is tuple and len(m.roots) == len(first.pins), 'invalid roots')
            for root in m.roots:
                _digest(root)
            if m.costs is None:
                missing = True
                continue
            _require(type(m.costs) is Costs, 'invalid costs')
            for axis in axes:
                _count(getattr(m.costs, axis))
            if reuse:
                _traffic(m.costs, c.capacity)
            fixed = m.roots, m.costs.retained, m.costs.cold_calls, m.costs.cold_bytes
            _require(invariant.setdefault(pos, fixed) == fixed, 'inconsistent roots, history or cold trace')

    def finish(outcome, rows=(), frontier=(), reason=None):
        return CacheComparison(contexts, choices, tuple(limits.items()), outcome, tuple(rows), tuple(frontier), reason)

    if missing or len(supplied) != len(contexts):
        return finish('incomplete', reason='missing context or measurement')

    db, volume = pack.db, pack.volume

    def snapshot():
        _require(pack.db is db and pack.volume is volume and not db.in_transaction and pack.blocks is None
                 and (volume is None or volume.provider is None), 'committed local package required')
        _require(pack.id == first.package_id and pack.head == first.head, 'stale or wrong catalog')
        if volume:
            _require(volume.latest()[0] == volume.serial, 'stale volume; reopen')
        return db.execute('PRAGMA data_version').fetchone(), db.total_changes

    initial = snapshot()
    rows = []
    for c in (contexts[:1] if reuse else contexts):
        _require(snapshot() == initial, 'catalog changed between comparisons')
        result = compare_batches(pack, c, alternatives=choices, measurements=supplied[c.cache], ceilings=limits,
                                 max_bytes=max_bytes, max_blocks=max_blocks, max_operations=max_operations,
                                 max_new_bytes=max_new_bytes)
        _require(snapshot() == initial, 'catalog changed during comparison')
        if result.outcome == 'incomplete':
            return finish('incomplete', reason=result.reason)
        for row in result.rows:  # includes excluded and locally dominated rows
            batch = row.estimate
            max_bytes -= batch.logical_bytes
            max_blocks -= batch.output_blocks
            max_operations -= batch.operations
            max_new_bytes -= batch.new_bytes
            rows.append(row)
    if reuse:
        # The first complete batch checked roots and retained bounds. Both are
        # invariant per position above; only share its immutable estimates.
        templates = tuple(rows)
        for c in contexts[1:]:
            _require(snapshot() == initial, 'catalog changed between comparisons')
            for template, m in zip(templates, supplied[c.cache], strict=True):
                excluded = tuple(k for k, cap in limits.items() if getattr(m.costs, k) > cap)
                rows.append(replace(template, measurement=m, excluded_by=excluded))
    eligible = [row for row in rows if not row.excluded_by]
    frontier = [row for row in eligible if not any(
        _dominates(other.measurement.costs, row.measurement.costs) for other in eligible)]
    if reuse:
        _require(snapshot() == initial, 'catalog changed during comparison')
    return finish('complete' if eligible else 'infeasible', rows, frontier)
