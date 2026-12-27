# SPDX-License-Identifier: MIT
"""Declared history staging including changed expected attempts on retained pieces."""
from dataclasses import dataclass

from .ozmapack_history_plan_delta import HistoryPlanDelta, history_plan_delta, history_plan_delta_maximum
from .ozmapack_reader import _label


@dataclass(frozen=True)
class AttemptStaging:
    delta: HistoryPlanDelta
    rotated: tuple  # retained locations in delta order
    rotated_bytes: int
    authority: str = 'none'

    @property
    def rotated_locations(self):
        return len(self.rotated)

    @property
    def staged_locations(self):
        return self.delta.total.staged_locations + self.rotated_locations

    @property
    def staged_bytes(self):
        return self.delta.total.staged_bytes + self.rotated_bytes


def _bindings(pairs, owners, max_locations):
    if type(pairs) not in (list, tuple) or not 1 <= len(pairs) <= max_locations:
        raise ValueError('invalid attempt bindings')
    result = {}
    for pair in tuple(pairs):
        if type(pair) is not tuple or len(pair) != 2:
            raise ValueError('expected (location, attempt) tuple')
        location, attempt = pair
        _label(location)
        _label(attempt)
        if location in result or owners.setdefault(attempt, location) != location:
            raise ValueError('ambiguous attempt binding')
        result[location] = attempt
    return result


def estimate_attempt_staging(pack, expected_package, *, baseline_pins, current_pins,
                             baseline_entries, union_entries, baseline_attempts, union_attempts,
                             scope, max_blocks, max_edges, max_memberships, max_entries,
                             max_locations, max_piece_bytes, max_staged_locations, max_staged_bytes):
    """Estimate one explicit transition on a trusted stable local catalog.

    Supply complete lists/tuples of (location, expected attempt ID) tuples
    before dict conversion. Include dropped targets on the baseline side.
    Within this scope each ID must identify one location across both sides.
    Plan limits apply per side. Both staging limits cover fresh pieces plus
    retained pieces with changed IDs, without credit for dropped pieces.
    This compares declarations only. No target checks, writes or grants.
    """
    if type(max_locations) is not int or not 1 <= max_locations <= 65536:
        raise ValueError('invalid location limit')
    if type(max_staged_locations) is not int or not 0 <= max_staged_locations <= 65536:
        raise ValueError('invalid staged location limit')
    owners = {}
    before = _bindings(baseline_attempts, owners, max_locations)
    after = _bindings(union_attempts, owners, max_locations)
    delta = history_plan_delta(pack, expected_package, baseline_pins=baseline_pins,
        current_pins=current_pins, baseline_entries=baseline_entries, union_entries=union_entries,
        scope=scope, max_blocks=max_blocks, max_edges=max_edges, max_memberships=max_memberships,
        max_entries=max_entries, max_locations=max_locations, max_piece_bytes=max_piece_bytes,
        max_staged_bytes=max_staged_bytes)
    return _estimate(delta, before, after, max_staged_locations, max_staged_bytes)


def estimate_attempt_staging_maximum(pack, expected_package, *, baseline_pins, current_pins,
                                     baseline_entries, union_entries, baseline_attempts, union_attempts,
                                     scope, max_blocks, max_edges, max_memberships,
                                     max_baseline_entries, max_baseline_locations, max_baseline_piece_bytes,
                                     max_union_entries, max_union_locations, max_union_piece_bytes,
                                     max_staged_locations, max_staged_bytes):
    """Estimate fresh and rotated pieces with independent large plan budgets.

    Supply complete (location, attempt ID) pairs for each side, including
    dropped baseline locations. Use a stable trusted local catalog and one
    caller-authorized namespace. Raw entries include repeats; each distinct
    fresh or rotated slot counts once. No target checks, writes or grants.
    """
    for limit in (max_baseline_locations, max_union_locations):
        if type(limit) is not int or not 1 <= limit <= 65536:
            raise ValueError('invalid location limit')
    owners = {}
    before = _bindings(baseline_attempts, owners, max_baseline_locations)
    after = _bindings(union_attempts, owners, max_union_locations)
    del owners
    delta = history_plan_delta_maximum(pack, expected_package, baseline_pins=baseline_pins,
        current_pins=current_pins, baseline_entries=baseline_entries, union_entries=union_entries,
        scope=scope, max_blocks=max_blocks, max_edges=max_edges, max_memberships=max_memberships,
        max_baseline_entries=max_baseline_entries, max_baseline_locations=max_baseline_locations,
        max_baseline_piece_bytes=max_baseline_piece_bytes, max_union_entries=max_union_entries,
        max_union_locations=max_union_locations, max_union_piece_bytes=max_union_piece_bytes,
        max_staged_locations=max_staged_locations, max_staged_bytes=max_staged_bytes)
    return _estimate(delta, before, after, max_staged_locations, max_staged_bytes)


def _estimate(delta, before, after, max_staged_locations, max_staged_bytes):
    if (before.keys() != (delta.retained.keys() | delta.source_only.keys()) or
            after.keys() != (delta.retained.keys() | delta.fresh.keys())):
        raise ValueError('inexact attempt coverage')
    rotated = tuple(loc for loc in delta.retained if before[loc] != after[loc])
    result = AttemptStaging(delta, rotated, sum(delta.retained[loc].length for loc in rotated))
    if result.staged_locations > max_staged_locations:
        raise ValueError('staged location limit exceeded')
    if result.staged_bytes > max_staged_bytes:
        raise ValueError('staged byte limit exceeded')
    return result
