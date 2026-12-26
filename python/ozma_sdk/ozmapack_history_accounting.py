# SPDX-License-Identifier: MIT
"""Read-only attribution of one exact leaf plan union across two explicit pin groups."""

from collections import Counter
from dataclasses import dataclass

from .ozmapack_plan_coverage import PlanCoverage, _inventory_coverage
from .ozmapack_plan_set import PlanSet, validate_plan_set
from .ozmapack_transition_plans import _pieces


@dataclass(frozen=True)
class Footprint:
    leaves: int
    leaf_bytes: int
    references: int
    replicas: int
    replica_bytes: int
    groups: int
    data0_bytes: int
    data1_bytes: int
    parity_bytes: int
    padding_bytes: int  # already included in data1_bytes

    @property
    def locations(self):
        return self.replicas + 3 * self.groups

    @property
    def piece_bytes(self):
        return self.replica_bytes + self.data0_bytes + self.data1_bytes + self.parity_bytes


@dataclass(frozen=True)
class HistoryAccounting:
    coverage: PlanCoverage
    plan_set: PlanSet
    baseline_count: int  # coverage.pins[:baseline_count], then the current pins
    baseline_only: Footprint
    shared: Footprint
    added_only: Footprint
    union: Footprint
    authority: str = 'none'


def account_history(pack, expected_package, *, baseline_pins, current_pins, entries, scope,
                    max_blocks, max_edges, max_memberships, max_entries, max_locations,
                    max_piece_bytes) -> HistoryAccounting:
    """Attribute complete plans to distinct leaves, never to physical storage.

    Supply two nonempty caller-authorized pin groups in one stable local catalog.
    Traversal uses dependencies_large limits. One ordered plan per digest must
    cover the whole selection. Shared leaves get their entire union plan once.
    added_only excludes new pieces on shared leaves: independently cost the
    actual baseline plan to measure a change. No retirement or placement implied.
    """
    return _account_history(pack, expected_package, baseline_pins=baseline_pins, current_pins=current_pins,
                            entries=entries, scope=scope, max_blocks=max_blocks, max_edges=max_edges,
                            max_memberships=max_memberships, max_entries=max_entries,
                            max_locations=max_locations, max_piece_bytes=max_piece_bytes)[0]


def _account_history(pack, expected_package, *, baseline_pins, current_pins, entries, scope,
                     max_blocks, max_edges, max_memberships, max_entries, max_locations, max_piece_bytes):
    if type(expected_package) is not str or pack.id != expected_package:
        raise ValueError('wrong package')
    if (type(baseline_pins) not in (list, tuple) or type(current_pins) not in (list, tuple)
            or not baseline_pins or not current_pins or len(baseline_pins) + len(current_pins) > 128):
        raise ValueError('invalid pin groups')
    split = len(baseline_pins)
    pins = tuple(baseline_pins) + tuple(current_pins)
    if type(entries) not in (list, tuple) or not 1 <= len(entries) <= 8192:
        raise ValueError('invalid plan entry count')
    entries = tuple(entries)
    checked = validate_plan_set(entries, scope=scope, max_entries=max_entries,
                                max_locations=max_locations, max_piece_bytes=max_piece_bytes)
    coverage = _inventory_coverage(pack, expected_package, pins, scope, checked.plans, checked.references,
                                   max_blocks, max_edges, max_memberships, True)
    if not coverage.exact:
        raise ValueError('exact plan coverage required')

    baseline, shared, added = Counter(), Counter(), Counter()
    owners = {}
    for key, block in coverage.leaves.items():
        old = any(i < split for i in block.references)
        new = any(i >= split for i in block.references)
        row = shared if old and new else baseline if old else added
        owners[key] = row
        row['leaves'] += 1
        row['leaf_bytes'] += block.logical_bytes
        row['references'] += len(block.references)
    pieces, groups = _pieces(coverage, entries)
    for piece in pieces.values():
        row = owners[piece.digest]
        row[piece.role] += 1
        row[piece.role + '_bytes'] += piece.length
        if piece.role == 'data1':
            row['padding'] += 2 * piece.length - checked.plans[piece.digest].length

    def totals(row):
        return Footprint(row['leaves'], row['leaf_bytes'], row['references'], row['replica'],
                         row['replica_bytes'], row['parity'], row['data0_bytes'], row['data1_bytes'],
                         row['parity_bytes'], row['padding'])

    union = totals(baseline + shared + added)
    if (union.locations, union.piece_bytes) != (checked.locations, checked.piece_bytes):
        raise ValueError('inconsistent piece accounting')
    result = HistoryAccounting(coverage, checked, split, totals(baseline), totals(shared), totals(added), union)
    return result, pieces, groups
