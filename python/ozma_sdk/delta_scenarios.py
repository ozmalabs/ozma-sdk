# SPDX-License-Identifier: MIT
"""Detached project scenarios and structural three-way merging."""

import json

from .delta_capacity import capacity
from .delta_difference import apply_difference, difference
from .delta_project import validate


def _copy(value):
    return json.loads(json.dumps(value, allow_nan=False))


def fork(plan):
    """Return a detached, validated copy of a project plan."""
    validate(plan)
    return validate(_copy(plan))


def compare(plans, team, *, rates, budget):
    """Evaluate named project scenarios using capacity scheduling."""
    if type(plans) is not dict:
        raise ValueError('plans must be a mapping')
    return {name: capacity(plan, team, rates=rates, budget=budget) for name, plan in plans.items()}


def merge(base, left, right):
    """Merge disjoint structural project edits, rejecting conflicts."""
    validate(base)
    validate(left)
    validate(right)
    left_edits = difference(base, left)
    right_edits = difference(base, right)
    combined = list(left_edits)
    for edit in right_edits:
        path = edit['path']
        overlap = next(
            (
                other
                for other in left_edits
                if path[: len(other['path'])] == other['path'] or other['path'][: len(path)] == path
            ),
            None,
        )
        if overlap is None:
            combined.append(edit)
        elif overlap != edit:
            raise ValueError('conflicting project edits')
    result = apply_difference(base, combined)
    validate(result)
    return result
