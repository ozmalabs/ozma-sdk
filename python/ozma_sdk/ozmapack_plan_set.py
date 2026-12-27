# SPDX-License-Identifier: MIT
"""Bounded preflight of complete leaf plans in one caller-defined namespace."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from .ozmapack import CHUNK
from .ozmapack_reader import LeafPlan, _label, _validate


@dataclass(frozen=True)
class PlanSet:
    scope: str
    plans: Mapping[str, LeafPlan]  # first occurrence order, prepare once per digest
    references: Mapping[str, tuple]  # original input indexes, including repeats
    locations: int
    piece_bytes: int  # sum of declared output lengths, including padding


def validate_plan_set(entries, *, scope: str, max_entries=8192, max_locations=65536,
                      max_piece_bytes=65536 * CHUNK) -> PlanSet:
    """Validate a list or tuple of (leaf digest, LeafPlan) tuples before preparation.

    Supply every declaration in the intended collision scope, before converting
    to a dict. Repeated digests require identical ordered plans. Limits count all
    input entries, then locations and piece lengths once per distinct digest.
    No reservation, cross-call check, byte verification or placement is implied.
    """
    return _validate_plan_set(entries, scope, max_entries, max_locations, max_piece_bytes, large=False)


def _validate_plan_set(entries, scope, max_entries, max_locations, max_piece_bytes, *, large):
    """Only the opt-in exact coverage path accepts more than 8192 entries."""
    _label(scope)
    for value, lower, upper in ((max_entries, 1, 32768 if large else 8192), (max_locations, 1, 65536),
                                (max_piece_bytes, 0, 65536 * CHUNK)):
        if type(value) is not int or not lower <= value <= upper:
            raise ValueError('invalid plan set limit')
    if type(entries) not in (list, tuple) or not 1 <= len(entries) <= max_entries:
        raise ValueError('invalid plan entry count')

    plans, references = {}, {}
    locations, groups = set(), set()
    total = 0
    for index, entry in enumerate(tuple(entries)):
        if type(entry) is not tuple or len(entry) != 2:
            raise ValueError('expected (digest, plan) tuple')
        key, plan = entry
        if (type(key) is not str or len(key) != 64
                or any(c not in '0123456789abcdef' for c in key)):
            raise ValueError('invalid leaf digest')
        _validate(plan)
        if not plan.copies and not plan.groups:
            raise ValueError('empty leaf plan')
        if any(None in group.slots for group in plan.groups):
            raise ValueError('incomplete coding group')
        if key in plans:
            if plans[key] != plan:
                raise ValueError(f'conflicting shared leaf plan at entry {index}')
            references[key].append(index)
            continue

        size = plan.length
        total += len(plan.copies) * size + 3 * len(plan.groups) * ((size + 1) // 2)
        if total > max_piece_bytes:
            raise ValueError('piece byte limit exceeded')
        slots = plan.copies + tuple(loc for group in plan.groups for loc in group.slots)
        if len(locations) + len(slots) > max_locations:
            raise ValueError('location limit exceeded')
        if not locations.isdisjoint(slots):
            raise ValueError(f'reused piece location at entry {index}')
        locations.update(slots)
        for group in plan.groups:
            if group.identity in groups:
                raise ValueError(f'reused coding group identity at entry {index}')
            groups.add(group.identity)
        plans[key] = plan
        references[key] = [index]

    return PlanSet(scope, MappingProxyType(plans),
                   MappingProxyType({k: tuple(v) for k, v in references.items()}),
                   len(locations), total)
