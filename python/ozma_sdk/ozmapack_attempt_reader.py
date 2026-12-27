# SPDX-License-Identifier: MIT
"""Opt-in attempt-bound provider for Package.open(path, blocks=reader)."""

from .ozmapack import CHUNK
from .ozmapack_layout import _digest
from .ozmapack_readback import PieceReadback
from .ozmapack_reader import Unavailable, _label, _validate, leaf_reader

class _AttemptBudget(ValueError):
    """An SDK leaf or range ceiling stopped the next piece request."""


def attempt_leaf_reader(*, authorize, select, authorize_target, readback, max_fetches, max_bytes):
    """Return a leaf callback with fresh, exact per-location attempt checks.

    select(key) returns (LeafPlan, ordered pairs of (location, stage ID)).
    Supply exactly one distinct expected stage per non-None location. The
    plan determines fetch order. The caller owns the trusted selection,
    non-reused IDs, stable grants and bounded, uncached readback(location,
    size) returning identity and data together as PieceReadback.

    Only literal True grants access. Denial and transport errors abort.
    Explicit Unavailable from readback and stale identities consume budget
    and permit fallback. Limits count attempts and requested payload bytes
    per leaf call. A successful read is not a scrub of unused alternatives.
    Cache hits bypass this provider: disable caching for fresh observations.
    """
    if not all(callable(f) for f in (authorize, select, authorize_target, readback)):
        raise TypeError('expected reader callbacks')
    if (type(max_fetches) is not int or not 1 <= max_fetches <= 32 or
            type(max_bytes) is not int or not 0 <= max_bytes <= 32 * CHUNK):
        raise ValueError('invalid attempt reader budget')

    def granted(key):
        try:
            return authorize(key) is True
        except Unavailable as exc:
            raise PermissionError('leaf access unconfirmed') from exc

    def read(key):
        _digest(key)
        if not granted(key):
            raise PermissionError('leaf access denied')
        selection = select(key)
        if type(selection) is not tuple or len(selection) != 2:
            raise ValueError('expected plan and attempts')
        plan, attempts = selection
        _validate(plan)
        if type(attempts) not in (list, tuple) or len(attempts) > 32:
            raise ValueError('invalid attempts')
        stages = {}
        for pair in tuple(attempts):
            if type(pair) is not tuple or len(pair) != 2:
                raise ValueError('invalid attempt')
            loc, stage = pair
            _label(loc)
            _label(stage)
            if loc in stages or stage in stages.values():
                raise ValueError('duplicate location or stage')
            stages[loc] = stage
        locations = set(plan.copies)
        for group in plan.groups:
            locations.update(slot for slot in group.slots if slot is not None)
        if stages.keys() != locations:
            raise ValueError('attempt selection mismatch')

        remaining = max_bytes
        used = []

        def check(loc):
            # leaf_reader catches Unavailable from fetch; a grant failure
            # must never be interpreted as an authorized missing piece.
            try:
                if not granted(key) or authorize_target(key, loc, stages[loc]) is not True:
                    raise PermissionError('attempt access denied')
            except Unavailable as exc:
                raise PermissionError('attempt access unconfirmed') from exc

        def fetch(loc, size):
            nonlocal remaining
            if size > remaining:
                raise _AttemptBudget('attempt byte budget exhausted')
            remaining -= size
            check(loc)
            try:
                row = readback(loc, size)
            except Unavailable:
                check(loc)
                raise
            check(loc)
            if type(row) is not PieceReadback:
                raise TypeError('expected PieceReadback')
            if (type(row.key) is not str or type(row.location) is not str or type(row.stage) is not str
                    or (row.key, row.location, row.stage) != (key, loc, stages[loc])):
                raise Unavailable('wrong attempt identity')
            used.append(loc)
            return row.data

        data = leaf_reader(authorize=granted, plan=lambda _: plan, fetch=fetch, max_fetches=max_fetches)(key)
        for loc in used:
            check(loc)
        return data

    return read
