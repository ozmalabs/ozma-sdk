# SPDX-License-Identifier: MIT
"""Optional local adapter for Package.open(path, blocks=reader).

The trusted caller supplies a live authorize(key) check, a bounded plan(key)
for that leaf ID, and fetch(location, exact_bytes). Locations are opaque IDs.
Raise Unavailable only for an authorized missing piece; denial must return
False from authorize or raise PermissionError, never masquerade as absence.
With the SDK cache, pass the same live access AND origin-presence check as
authorize there too. A cache hit does not call this provider.
"""

from dataclasses import dataclass

from .ozmapack import CHUNK, _leaf


class Unavailable(OSError):
    """An authorized location was unavailable, or no valid leaf was recovered."""


@dataclass(frozen=True)
class XorGroup:
    """One encoding instance. Split at ceil(length/2), right-pad D1 with zero.

    Slots are D0, D1, D0 XOR D1, in that order. None denotes known absence.
    """

    identity: str
    slots: tuple


@dataclass(frozen=True)
class LeafPlan:
    """Exact original byte length and ordered alternatives for one leaf."""

    length: int
    copies: tuple = ()
    groups: tuple = ()


def _label(value):
    if type(value) is not str or not 0 < len(value) <= 256 or not value.strip():
        raise ValueError('invalid location or group ID')


def _validate(plan):
    if (type(plan) is not LeafPlan or type(plan.length) is not int or not 0 <= plan.length <= CHUNK
            or type(plan.copies) is not tuple or type(plan.groups) is not tuple
            or len(plan.copies) + 3 * len(plan.groups) > 32):
        raise ValueError('invalid or oversized leaf plan')
    locations = set()
    for location in plan.copies:
        _label(location)
        locations.add(location)
    if len(locations) != len(plan.copies):
        raise ValueError('duplicate copy location')
    seen = set()
    for group in plan.groups:
        if type(group) is not XorGroup or type(group.slots) is not tuple or len(group.slots) != 3:
            raise ValueError('invalid coding group')
        _label(group.identity)
        if group.identity in seen:
            raise ValueError('duplicate coding group')
        seen.add(group.identity)
        for location in group.slots:
            if location is not None:
                _label(location)
                if location in locations:
                    raise ValueError('duplicate piece location')
                locations.add(location)


def _join(i, a, j, b, length):
    if j == 1:
        left, right = a, b
    else:
        other = bytes(x ^ y for x, y in zip(a, b))
        left, right = (a, other) if i == 0 else (other, a)
    if length % 2 and right[-1] != 0:
        return None
    return (left + right)[:length]


def leaf_reader(*, authorize, plan, fetch, max_fetches=8):
    """Return a thin-leaf callback. Budget is per invocation, including misses.

    Try copies then independent groups, never combining different groups.
    Only literal True authorizes. Unexpected callback errors propagate. The
    caller bounds transport, allocation and latency inside each callback.
    """
    if type(max_fetches) is not int or not 1 <= max_fetches <= 32:
        raise ValueError('invalid fetch budget')
    if not all(callable(fn) for fn in (authorize, plan, fetch)):
        raise TypeError('expected reader callbacks')

    def read(key):
        if authorize(key) is not True:
            raise PermissionError('leaf access denied')
        spec = plan(key)
        _validate(spec)
        remaining = max_fetches

        def get(location, length):
            nonlocal remaining
            if not remaining:
                raise Unavailable('leaf fetch budget exhausted')
            if authorize(key) is not True:
                raise PermissionError('leaf access denied')
            remaining -= 1
            try:
                raw = fetch(location, length)
            except Unavailable:
                return None
            if type(raw) is not bytes:
                raise TypeError('fetch must return bytes')
            return raw if len(raw) == length else None

        for location in spec.copies:
            raw = get(location, spec.length)
            if raw is not None and _leaf(raw) == key:
                return raw
        width = (spec.length + 1) // 2
        for group in spec.groups:
            pieces = []
            if sum(slot is not None for slot in group.slots) < 2:
                continue
            for j, location in enumerate(group.slots):
                if location is None:
                    continue
                b = get(location, width)
                if b is None:
                    continue
                for i, a in pieces:
                    raw = _join(i, a, j, b, spec.length)
                    if raw is not None and _leaf(raw) == key:
                        return raw
                pieces.append((j, b))
        raise Unavailable('no valid leaf available')

    return read
