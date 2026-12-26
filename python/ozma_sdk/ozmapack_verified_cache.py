# SPDX-License-Identifier: MIT
"""One bounded, read-only cache matrix over shared live protection histories."""
from dataclasses import dataclass, replace

from .ozmapack import _require
from .ozmapack_batch_comparison import Measurement, _AXES, _context, _count, _layouts
from .ozmapack_cache_context_comparison import Trial, compare_cache_contexts_once
from .ozmapack_preview_identity import PreviewManifest, _snapshot
from .ozmapack_verified_comparison import (Preview, TrustedOption, TrustedSelection,
                                           VerifiedComparison, VerifiedRow, compare_verified)


@dataclass(frozen=True)
class VerifiedCacheComparison(VerifiedComparison):
    @property
    def ties(self):
        groups = {}
        for row in self.frontier:
            groups.setdefault(row.axes, []).append(row)
        return tuple(tuple(group) for group in groups.values() if len(group) > 1)


def compare_verified_cache(source, *, contexts, selections, previews, baseline, scope, confirm, ceilings,
                           max_staging, max_final, max_bytes, max_blocks, max_operations, max_new_bytes,
                           max_positions, max_inventory_blocks, max_edges, max_memberships,
                           max_entries, max_locations, max_piece_bytes):
    """Context-major tuples of trusted selections and corresponding live Preview tuples.

    Independently attest every cell, including current grants in permissions and
    ordered policy evidence. Share the exact baseline and per-layout entries
    tuple objects across selections. Only cache identity and measured warm/peak
    costs may vary. confirm(context, trusted_option, preview) must independently
    confirm the exact binding and current read grants before and after work.
    No persistent reuse, delegation of authority or writes.
    """
    def incomplete(reason):
        return VerifiedCacheComparison('incomplete', (), (), reason)

    _require(callable(confirm) and type(contexts) is tuple and 1 <= len(contexts) <= 128 and type(selections) is tuple
             and len(selections) == len(contexts) and type(previews) is tuple
             and len(previews) <= len(contexts), 'invalid cache matrix')
    for c in contexts:
        _context(c)
        _require(c == replace(contexts[0], cache=c.cache), 'different batch scope or capacity')
    _require(len({c.cache for c in contexts}) == len(contexts), 'duplicate cache context')
    for value, cap in ((max_bytes,128<<20), (max_blocks,32768), (max_operations,262144),
                       (max_new_bytes,128<<20), (max_positions,16384), (max_inventory_blocks,131072),
                       (max_edges,1048576), (max_memberships,1048576), (max_entries,131072),
                       (max_locations,262144), (max_piece_bytes,1<<32), (max_staging,1<<32), (max_final,1<<32)):
        _require(type(value) is int and 0 <= value <= cap, 'invalid joint limit')
    _require(type(ceilings) is dict and len(ceilings) <= len(_AXES), 'invalid ceilings')
    ceilings = ceilings.copy()
    for key,cap in ceilings.items():
        _require(type(key) is str and key in _AXES, 'invalid ceiling')
        _count(cap)
    first = selections[0]
    _require(type(scope) is str and type(baseline) is tuple and 1 <= len(baseline) <= 8192, 'invalid baseline')
    _require(type(first) is TrustedSelection and type(first.options) is tuple and 1 <= len(first.options) <= 32
             and type(first.baseline) is tuple and 1 <= len(first.baseline) <= 8192
             and len(first.options)*len(contexts) <= 512, 'invalid selection size')
    width = len(first.options)
    n = len(contexts[0].pins)
    for c, selection in zip(contexts, selections):
        _require(type(selection) is TrustedSelection and selection.scope == scope
                 and selection.baseline is first.baseline and type(selection.options) is tuple
                 and len(selection.options) == width, 'different selection')
        for t in selection.options:
            _require(type(t) is TrustedOption and type(t.manifest) is PreviewManifest
                     and type(t.measurement) is Measurement and type(t.entries) is tuple
                     and 1 <= len(t.entries) <= 8192, 'invalid trusted option')
            m = t.manifest
            _layouts(m.layouts,n)
            _require(m.context == c and type(m.pins) is tuple and 2*n <= len(m.pins) <= 128
                     and type(m.roots) is tuple and type(m.policy_ids) is tuple
                     and len(m.roots) == len(m.policy_ids) == len(m.pins), 'invalid trusted history')
    # Extra batch pass plus a full ordered evidence check per additional cell.
    extra = n*width + (len(contexts)-1)*sum(len(t.manifest.pins) for t in first.options)
    required = extra + n + sum(2*n + 2*len(t.manifest.pins) for t in first.options)
    if max_positions < required:
        return incomplete('joint position limit')
    if len(previews) < len(contexts):
        return incomplete('missing cache trial')
    trials = []
    for c, selection, views in zip(contexts, selections, previews):
        _require(type(views) is tuple and len(views) <= width, 'invalid preview count')
        if len(views) < width:
            return incomplete('missing preview')
        for i,(t,v) in enumerate(zip(selection.options, views)):
            a = first.options[i]
            _require(type(v) is Preview and type(v.measurement) is Measurement, 'invalid preview')
            if v.policy is None or v.measurement.costs is None or t.measurement.costs is None:
                return incomplete('missing policy or costs')
            _require(v.pack is previews[0][i].pack and t.entries is a.entries
                     and t.manifest == replace(a.manifest,context=c)
                     and v.measurement == t.measurement and v.measurement.layouts == a.manifest.layouts
                     and type(v.policy) is tuple and len(v.policy) == len(t.manifest.pins)
                     and v.policy == previews[0][i].policy,
                     'different preview, manifest, declarations, policy or measurement')
        trials.append(Trial(c,tuple(v.measurement for v in views)))

    def snapshot():
        c = contexts[0]
        return (_snapshot(source,c.package_id,c.head), tuple(_snapshot(v.pack,c.package_id,t.manifest.tip)
                for t,v in zip(first.options,previews[0])))

    def check_grants():
        for c,selection,views in zip(contexts,selections,previews):
            for t,v in zip(selection.options,views):
                if confirm(c,t,v) is not True:
                    raise PermissionError('unconfirmed preview or grants')

    initial = snapshot()
    check_grants()
    _require(snapshot() == initial, 'catalog changed during confirmation')
    # One pass for the cache matrix, two for compare_verified (including verify_preview).
    work = dict(max_bytes=max_bytes//3, max_blocks=max_blocks//3, max_operations=max_operations//3,
                max_new_bytes=max_new_bytes//3)
    cache = compare_cache_contexts_once(source,contexts=contexts,alternatives=tuple(t.manifest.layouts for t in first.options),
        trials=tuple(trials),ceilings=ceilings,**work)
    _require(snapshot() == initial, 'catalog changed during cache comparison')
    if cache.outcome == 'incomplete':
        return incomplete(cache.reason)
    protected = compare_verified(source,contexts[0],selection=first,previews=previews[0],baseline=baseline,
        scope=scope,ceilings=ceilings,max_staging=max_staging,max_final=max_final,
        max_positions=max_positions-extra,max_inventory_blocks=max_inventory_blocks,max_edges=max_edges,
        max_memberships=max_memberships,max_entries=max_entries,max_locations=max_locations,
        max_piece_bytes=max_piece_bytes,**{k:2*v for k,v in work.items()})
    _require(snapshot() == initial, 'catalog changed during verification')
    if protected.outcome == 'incomplete':
        return incomplete(protected.reason)
    rows = []
    for pos,batch in enumerate(cache.rows):
        ref = protected.rows[pos % width]
        _require(batch.measurement == trials[pos//width].measurements[pos%width]
                 and batch.estimate == ref.batch.estimate, 'inconsistent batch estimate')
        over = batch.excluded_by + tuple(k for k,x,cap in (('staging',ref.staging,max_staging),
                                         ('final',ref.final,max_final)) if x > cap)
        rows.append(VerifiedRow(batch,ref.tip,ref.staging,ref.final,over))
    eligible = [(r,r.axes) for r in rows if not r.excluded_by]
    frontier = tuple(r for r,x in eligible if not any(y != x and all(a <= b for a,b in zip(y,x))
                                                     for _,y in eligible))
    check_grants()
    _require(snapshot() == initial, 'catalog changed during joint comparison')
    return VerifiedCacheComparison('complete' if eligible else 'infeasible',tuple(rows),frontier,None)
