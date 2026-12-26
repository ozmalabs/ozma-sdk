# SPDX-License-Identifier: MIT
"""Prepare one caller-selected missing OzmaPack piece in memory."""

from .ozmapack_encode import prepare_leaf
from .ozmapack_reader import LeafPlan, XorGroup, _label, _validate, leaf_reader


def prepare_missing_piece(key: str, *, plan: LeafPlan, location: str, authorize, fetch,
                          max_fetches: int = 8) -> bytes:
    """Return just the requested replica or XOR-group slot, never fetching it.

    The caller identifies the missing location in a complete, trusted plan.
    authorize(key) and fetch(source, length) follow the leaf_reader contract.
    Source IDs must not alias the target. No publication, write or durability
    assertion is implied by returning the bytes.
    """
    if (type(key) is not str or len(key) != 64
            or any(c not in '0123456789abcdef' for c in key)):
        raise ValueError('invalid leaf digest')
    _validate(plan)
    _label(location)
    if any(None in group.slots for group in plan.groups):
        raise ValueError('incomplete coding group')
    if location not in plan.copies and not any(location in group.slots for group in plan.groups):
        raise ValueError('target absent from plan')

    # Keep slot indexes and group boundaries intact. Only the reader sees a hole.
    sources = LeafPlan(
        plan.length,
        tuple(loc for loc in plan.copies if loc != location),
        tuple(XorGroup(group.identity, tuple(None if loc == location else loc for loc in group.slots))
              for group in plan.groups),
    )
    read = leaf_reader(authorize=authorize, plan=lambda _: sources, fetch=fetch, max_fetches=max_fetches)
    return prepare_leaf(key, read(key), plan=plan)[location]
