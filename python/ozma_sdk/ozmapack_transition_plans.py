# SPDX-License-Identifier: MIT
"""Read-only comparison of two complete leaf plans for the same explicit pins."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from .ozmapack_dependencies import Pin
from .ozmapack_plan_coverage import PlanCoverage, plan_coverage


@dataclass(frozen=True)
class Piece:
    digest: str
    role: str  # replica, data0, data1 or parity
    group: str | None
    length: int


@dataclass(frozen=True)
class Transition:
    source: PlanCoverage
    destination: PlanCoverage
    retained: Mapping[str, Piece]
    fresh: Mapping[str, Piece]
    source_only: Mapping[str, Piece]  # no deletion authority
    conflicts: Mapping[str, tuple]  # location -> (source piece, destination piece)
    group_conflicts: Mapping[str, tuple]  # group ID -> (source digest, destination digest)

    @property
    def has_conflicts(self):
        return bool(self.conflicts or self.group_conflicts)


def _snapshot(values, limit, item_type):
    if type(values) not in (list, tuple) or not 1 <= len(values) <= limit:
        raise ValueError('invalid transition input count')
    values = tuple(values)
    if any(type(item) is not item_type for item in values):
        raise ValueError('invalid transition input')
    return values


def _pieces(coverage, entries):
    # Coverage validated all repeats as identical, including their order.
    return _plan_pieces((key, entries[indexes[0]][1]) for key, indexes in coverage.plan_entries.items())


def _plan_pieces(plans):
    pieces, groups = {}, {}
    for digest, plan in plans:
        for location in plan.copies:
            pieces[location] = Piece(digest, 'replica', None, plan.length)
        for group in plan.groups:
            groups[group.identity] = digest
            for role, location in zip(('data0', 'data1', 'parity'), group.slots):
                pieces[location] = Piece(digest, role, group.identity, (plan.length + 1) // 2)
    return pieces, groups


def compare_plans(pack, expected_package, *, scope, source_pins, source_entries,
                  destination_pins, destination_entries) -> Transition:
    """Compare exact logical piece identities in one caller-authorized namespace.

    Both ordered pin lists must match, including repeats and generations. Both
    plans must exactly cover the selected leaves. Fresh means absent from the
    supplied source IDs only. No physical alias, safety or deletion conclusion.
    """
    pins = _snapshot(source_pins, 128, Pin)
    if pins != _snapshot(destination_pins, 128, Pin):
        raise ValueError('transition pins differ')
    old = _snapshot(source_entries, 8192, tuple)
    new = _snapshot(destination_entries, 8192, tuple)
    source = plan_coverage(pack, expected_package, pins, old, scope=scope)
    if not source.exact:
        raise ValueError('inexact source coverage')
    destination = plan_coverage(pack, expected_package, pins, new, scope=scope)
    if not destination.exact:
        raise ValueError('inexact destination coverage')

    before, old_groups = _pieces(source, old)
    after, new_groups = _pieces(destination, new)
    return Transition(source, destination, *_changes(before, old_groups, after, new_groups))


def _changes(before, old_groups, after, new_groups):
    """Compare validated piece maps across the entire supplied namespace."""
    retained, fresh, conflicts = {}, {}, {}
    for location, piece in after.items():
        if location not in before:
            fresh[location] = piece
        elif before[location] == piece:
            retained[location] = piece
        else:
            conflicts[location] = before[location], piece
    source_only = {loc: piece for loc, piece in before.items() if loc not in after}
    group_conflicts = {g: (old_groups[g], key) for g, key in new_groups.items()
                       if g in old_groups and old_groups[g] != key}
    return tuple(MappingProxyType(m) for m in (retained, fresh, source_only, conflicts, group_conflicts))
