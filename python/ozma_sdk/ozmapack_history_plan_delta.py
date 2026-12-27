# SPDX-License-Identifier: MIT
"""Declared payload changes from a baseline to a union retaining every baseline pin."""

from collections import Counter
from dataclasses import dataclass
from typing import Mapping

from .ozmapack import CHUNK
from .ozmapack_history_accounting import HistoryAccounting, _account_history
from .ozmapack_plan_set import PlanSet, _validate_plan_set
from .ozmapack_transition_plans import Piece, _changes, _plan_pieces


@dataclass(frozen=True)
class PlanChange:
    staged_locations: int
    staged_bytes: int
    removed_locations: int
    removed_bytes: int

    @property
    def net_bytes(self):
        return self.staged_bytes - self.removed_bytes


@dataclass(frozen=True)
class HistoryPlanDelta:
    baseline: PlanSet
    history: HistoryAccounting
    retained: Mapping[str, Piece]
    fresh: Mapping[str, Piece]
    source_only: Mapping[str, Piece]
    baseline_only: PlanChange
    shared: PlanChange
    added_only: PlanChange
    total: PlanChange
    authority: str = 'none'


def history_plan_delta(pack, expected_package, *, baseline_pins, current_pins, baseline_entries,
                       union_entries, scope, max_blocks, max_edges, max_memberships, max_entries,
                       max_locations, max_piece_bytes, max_staged_bytes) -> HistoryPlanDelta:
    """Compare two explicit complete declarations in one caller-authorized namespace.

    Plan limits apply independently to each side; inventory limits apply once
    to the union. Staging charges every fresh slot, including padded pieces,
    before any subtraction. Removed means absent from the proposed plan only.
    No writes, grants, retirement, policy or physical placement conclusions.
    """
    limits = max_entries, max_locations, max_piece_bytes
    return _delta(pack, expected_package, baseline_pins, current_pins, baseline_entries,
                  union_entries, scope, max_blocks, max_edges, max_memberships, limits, limits,
                  65536, max_staged_bytes, large=False)


def history_plan_delta_maximum(pack, expected_package, *, baseline_pins, current_pins,
                               baseline_entries, union_entries, scope, max_blocks, max_edges,
                               max_memberships, max_baseline_entries, max_baseline_locations,
                               max_baseline_piece_bytes, max_union_entries, max_union_locations,
                               max_union_piece_bytes, max_staged_locations, max_staged_bytes) -> HistoryPlanDelta:
    """Compare exact declarations with separate limits for up to 32768 entries per side.

    Supply complete lists in a single trusted, caller-authorized scope. Both
    pin groups share one inventory traversal. Repeated declarations consume
    entries; distinct slots consume locations and encoded bytes. Staging
    charges all fresh locations and bytes without subtracting removals.
    No writes, grants, target observations or retirement authority.
    """
    before = max_baseline_entries, max_baseline_locations, max_baseline_piece_bytes
    after = max_union_entries, max_union_locations, max_union_piece_bytes
    return _delta(pack, expected_package, baseline_pins, current_pins, baseline_entries,
                  union_entries, scope, max_blocks, max_edges, max_memberships, before, after,
                  max_staged_locations, max_staged_bytes, large=True)


def _delta(pack, expected_package, baseline_pins, current_pins, baseline_entries, union_entries,
           scope, max_blocks, max_edges, max_memberships, baseline_limits, union_limits,
           max_staged_locations, max_staged_bytes, *, large):
    if type(max_staged_locations) is not int or not 0 <= max_staged_locations <= 65536:
        raise ValueError('invalid staging location limit')
    if type(max_staged_bytes) is not int or not 0 <= max_staged_bytes <= 65536 * CHUNK:
        raise ValueError('invalid staging limit')
    baseline = _validate_plan_set(baseline_entries, scope, *baseline_limits, large=large)
    max_entries, max_locations, max_piece_bytes = union_limits
    history, after, new_groups = _account_history(
        pack, expected_package, baseline_pins=baseline_pins, current_pins=current_pins,
        entries=union_entries, scope=scope, max_blocks=max_blocks, max_edges=max_edges,
        max_memberships=max_memberships, max_entries=max_entries, max_locations=max_locations,
        max_piece_bytes=max_piece_bytes, large=large)

    # The baseline is the prefix of this exact inventory. Validate its own
    # digest set and lengths independently, without a second catalog walk.
    old, shared, added = Counter(), Counter(), Counter()
    owners = {}
    for key, block in history.coverage.leaves.items():
        prior = any(i < history.baseline_count for i in block.references)
        current = any(i >= history.baseline_count for i in block.references)
        if prior and (key not in baseline.plans or baseline.plans[key].length != block.logical_bytes):
            raise ValueError('inexact baseline coverage')
        owners[key] = shared if prior and current else old if prior else added
    if len(baseline.plans) != history.baseline_only.leaves + history.shared.leaves:
        raise ValueError('inexact baseline coverage')

    before, old_groups = _plan_pieces(baseline.plans.items())
    retained, fresh, removed, conflicts, group_conflicts = _changes(before, old_groups, after, new_groups)
    if conflicts or group_conflicts:
        raise ValueError('conflicting piece location or group identity')
    for kind, pieces in (('staged', fresh), ('removed', removed)):
        for piece in pieces.values():
            row = owners[piece.digest]
            row[kind] += 1
            row[kind + '_bytes'] += piece.length

    def change(row):
        return PlanChange(row['staged'], row['staged_bytes'], row['removed'], row['removed_bytes'])

    total = change(old + shared + added)
    if total.staged_locations > max_staged_locations:
        raise ValueError('staged location limit exceeded')
    if total.staged_bytes > max_staged_bytes:
        raise ValueError('staged byte limit exceeded')
    if total.net_bytes != history.union.piece_bytes - baseline.piece_bytes:
        raise ValueError('inconsistent plan delta')
    return HistoryPlanDelta(baseline, history, retained, fresh, removed, change(old), change(shared),
                            change(added), total)
