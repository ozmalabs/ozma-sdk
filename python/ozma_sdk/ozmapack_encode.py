# SPDX-License-Identifier: MIT
"""Prepare one OzmaPack leaf for a caller-supplied ozmapack_reader plan."""

from types import MappingProxyType
from typing import Mapping

from .ozmapack import _leaf
from .ozmapack_reader import LeafPlan, _validate


def prepare_leaf(key: str, data: bytes, *, plan: LeafPlan) -> Mapping[str, bytes]:
    """Return immutable location -> bytes for all explicitly requested pieces.

    The reader permits absent slots; preparation requires complete groups.
    Locations are unique within this plan. The caller owns cross-leaf naming.
    Equal pieces can share memory. This performs no I/O and establishes no
    storage, independent copies, availability or durability.
    """
    _validate(plan)
    if not plan.copies and not plan.groups:
        raise ValueError('empty leaf plan')
    if any(None in group.slots for group in plan.groups):
        raise ValueError('incomplete coding group')
    if type(data) is not bytes or len(data) != plan.length:
        raise ValueError('expected exact leaf bytes')
    if type(key) is not str or key != _leaf(data):
        raise ValueError('leaf digest mismatch')

    pieces = dict.fromkeys(plan.copies, data)
    if plan.groups:
        width = (plan.length + 1) // 2
        left = data[:width]
        right = data[width:].ljust(width, b'\0')
        parity = bytes(x ^ y for x, y in zip(left, right))
        for group in plan.groups:
            pieces.update(zip(group.slots, (left, right, parity)))
    return MappingProxyType(pieces)
