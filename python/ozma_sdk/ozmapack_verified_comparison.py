# SPDX-License-Identifier: MIT
"""Bounded comparison on caller-trusted manifests and live compact previews."""
from dataclasses import dataclass

from .ozmapack import _require
from .ozmapack_batch_comparison import Measurement, Row, _AXES, _context, _layouts, compare_batches
from .ozmapack_history_plan_delta import history_plan_delta
from .ozmapack_plan_coverage import _inventory_coverage
from .ozmapack_plan_set import validate_plan_set
from .ozmapack_preview_identity import PreviewManifest, _snapshot, verify_preview


@dataclass(frozen=True)
class TrustedOption:
    manifest: PreviewManifest
    measurement: Measurement
    entries: tuple  # complete ordered union declarations for this manifest


@dataclass(frozen=True)
class TrustedSelection:
    scope: str
    baseline: tuple
    options: tuple


@dataclass(frozen=True)
class Preview:
    pack: object  # live, independently opened, read-only compact package
    measurement: Measurement
    policy: tuple | None  # observed (pin, policy digest) in manifest order


@dataclass(frozen=True)
class VerifiedRow:
    batch: Row
    tip: str
    staging: int
    final: int
    excluded_by: tuple

    @property
    def axes(self):
        return tuple(getattr(self.batch.measurement.costs, k) for k in _AXES) + (self.staging, self.final)


@dataclass(frozen=True)
class VerifiedComparison:
    outcome: str
    rows: tuple
    frontier: tuple
    reason: str | None
    authority: str = 'none'


def compare_verified(source, context, *, selection, previews, baseline, scope, ceilings,
                     max_staging, max_final, max_bytes, max_blocks, max_operations, max_new_bytes,
                     max_positions, max_inventory_blocks, max_edges, max_memberships,
                     max_entries, max_locations, max_piece_bytes):
    """Compare the entire ordered trusted selection; never execute a decision.

    Baseline and union entries, measurement identities and manifests must be
    independently trusted together. No detached deltas. Work budgets are
    aggregate, conservatively reserved equally across repeated SDK passes.
    max_staging and max_final filter rows, independently of work budgets.
    """
    _context(context)
    _require(type(selection) is TrustedSelection and type(selection.baseline) is tuple
             and 1 <= len(selection.baseline) <= 8192 and type(scope) is str
             and selection.scope == scope, 'invalid trusted selection')
    trusted = selection.options
    _require(type(trusted) is tuple and 1 <= len(trusted) <= 32 and type(previews) is tuple
             and len(previews) <= len(trusted), 'invalid option count')
    count = len(trusted)
    for value, cap in ((max_staging, 1<<32), (max_final, 1<<32), (max_bytes, 256<<20),
                       (max_blocks, 65536), (max_operations, 524288), (max_new_bytes, 256<<20),
                       (max_positions, 16384), (max_inventory_blocks, 131072), (max_edges, 1048576),
                       (max_memberships, 1048576), (max_entries, 131072), (max_locations, 262144),
                       (max_piece_bytes, 1<<32)):
        _require(type(value) is int and 0 <= value <= cap, 'invalid comparison budget')
    _require(type(baseline) is tuple and 1 <= len(baseline) <= 8192, 'invalid baseline')
    n = len(context.pins)
    tips = {}
    for t in trusted:
        _require(type(t) is TrustedOption and type(t.manifest) is PreviewManifest
                 and type(t.measurement) is Measurement and type(t.entries) is tuple
                 and 1 <= len(t.entries) <= 8192, 'invalid trusted option')
        _context(t.manifest.context)
        _layouts(t.manifest.layouts, n)
        tips[t.manifest.layouts] = t.manifest.tip
        _require(t.manifest.context == context and t.measurement.context == context
                 and t.measurement.layouts == t.manifest.layouts, 'trusted context mismatch')
        _require(type(t.manifest.pins) is tuple and len(t.manifest.pins) <= 128, 'invalid manifest extent')
    for v in previews:
        _require(type(v) is Preview and type(v.measurement) is Measurement, 'invalid preview')
        _layouts(v.measurement.layouts, n)
        _require(v.measurement.layouts in tips, 'unexpected preview')
    if n + sum(2*n + 2*len(t.manifest.pins) for t in trusted) > max_positions:
        return VerifiedComparison('incomplete', (), (), 'insufficient aggregate position budget')
    start = _snapshot(source, context.package_id, context.head)

    def snapshot():
        return tuple(_snapshot(v.pack, context.package_id, tips[v.measurement.layouts]) for v in previews)

    snapshots = snapshot()

    def finish(outcome, rows=(), frontier=(), reason=None):
        _require(start == _snapshot(source, context.package_id, context.head) and snapshots == snapshot(),
            'catalog changed during comparison')
        return VerifiedComparison(outcome, tuple(rows), tuple(frontier), reason)

    # compare_batches charges cumulative costs. Each verify_preview repeats
    # exactly its batch; pass that row's measured work as its own ceiling.
    measured = compare_batches(source, context, alternatives=tuple(t.manifest.layouts for t in trusted),
        measurements=tuple(v.measurement for v in previews), ceilings=ceilings,
        max_bytes=max_bytes//2, max_blocks=max_blocks//2, max_operations=max_operations//2,
        max_new_bytes=max_new_bytes//2)
    if measured.outcome == 'incomplete':
        return finish('incomplete', reason=measured.reason)
    # One baseline inventory, plus verification and delta for each option.
    passes = 1 + 2*count
    inventory = dict(max_blocks=min(32768,max_inventory_blocks//passes),
                     max_edges=min(262144,max_edges//passes),
                     max_memberships=min(262144,max_memberships//passes))
    # Include baseline validation once and again on every delta call.
    plan_limits = dict(max_entries=min(8192,max_entries//passes),
                       max_locations=min(65536,max_locations//passes), max_piece_bytes=max_piece_bytes//passes)
    if not plan_limits['max_entries'] or not plan_limits['max_locations']:
        return finish('incomplete', reason='insufficient aggregate work budget')
    if any(len(x) > plan_limits['max_entries'] for x in (baseline, *(t.entries for t in trusted))):
        return finish('incomplete', reason='entry reservation exceeded')
    try:
        common = validate_plan_set(baseline, scope=scope, **plan_limits)
        _require(baseline == selection.baseline, 'baseline declarations mismatch')
        base = _inventory_coverage(source, context.package_id, context.pins, scope, common.plans,
                                   common.references, large=True, **inventory)
        _require(base.exact, 'inexact source baseline')
        rows = []
        for t,v,row in zip(trusted,previews,measured.rows,strict=True):
            m = t.manifest
            _require(t.measurement == v.measurement == row.measurement, 'measurement identity mismatch')
            if v.policy is None:
                return finish('incomplete', reason='missing policy evidence')
            b = row.estimate
            verify_preview(source,v.pack,m,context=context,batch=b,policy=v.policy,max_positions=len(m.pins),
                max_bytes=b.logical_bytes,max_blocks=b.output_blocks,max_operations=b.operations,
                max_new_bytes=b.new_bytes,max_inventory_blocks=inventory['max_blocks'],
                max_edges=inventory['max_edges'],max_memberships=inventory['max_memberships'])
            d = history_plan_delta(v.pack,context.package_id,baseline_pins=context.pins,current_pins=m.pins[n:],
                baseline_entries=baseline,union_entries=t.entries,scope=scope,**inventory,**plan_limits,
                max_staged_bytes=plan_limits['max_piece_bytes'])
            c = d.history.coverage
            _require(d.baseline == common and c.roots == m.roots and c.pins == m.pins and c.exact
                     and c.roots[:n] == base.roots, 'preview coverage mismatch')
            retained = sum(x.block_bytes for blocks in (c.leaves,c.branches) for x in blocks.values())
            _require(retained == row.measurement.costs.retained, 'retained cost mismatch')
            staging, final = d.total.staged_bytes, d.history.union.piece_bytes
            over = row.excluded_by + tuple(k for k,x,limit in (('staging',staging,max_staging),
                ('final',final,max_final)) if x > limit)
            rows.append(VerifiedRow(row,m.tip,staging,final,over))
    except ValueError as exc:
        if str(exc) in ('dependency block limit','dependency edge limit','dependency membership limit',
                        'piece byte limit exceeded','location limit exceeded'):
            return finish('incomplete', reason=str(exc))
        raise
    eligible = [r for r in rows if not r.excluded_by]
    def dominates(a,b):
        x,y = a.axes,b.axes
        return x != y and all(i <= j for i,j in zip(x,y))
    frontier = [r for r in eligible if not any(dominates(other,r) for other in eligible)]
    return finish('complete' if eligible else 'infeasible',rows,frontier)
