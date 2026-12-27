# SPDX-License-Identifier: MIT
"""Conditional loss assessment for complete replicas. No I/O or recovery."""
from dataclasses import dataclass
from itertools import combinations
from math import comb

from .ozmapack import _require
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest


@dataclass(frozen=True)
class Copy:
    identity: str
    domains: tuple
    state: str  # supported, unavailable, denied or incomplete


@dataclass(frozen=True)
class Component:
    identity: str
    copies: tuple  # interchangeable complete replicas of this component


@dataclass(frozen=True)
class Owner:
    source: str
    pin: Pin
    payload: tuple  # exact component IDs required by this pin
    depth: int
    named: tuple  # tuple of simultaneous loss tuples


@dataclass(frozen=True)
class Selection:
    package: str
    head: str
    approval: str  # external approval reference, never established here
    epoch: str
    observed: int
    expires: int
    manifest: Component
    catalog: Component
    payload: tuple  # all required history components, including historical-only data
    owners: tuple


@dataclass(frozen=True)
class Case:
    losses: tuple
    history: str
    pins: tuple  # states in owner order
    gaps: tuple  # (component identity, state) including simultaneous failures
    depth_owners: tuple  # original indexes, separate from named requests
    named_owners: tuple


@dataclass(frozen=True)
class Report:
    outcome: str  # complete assessment or incomplete input
    as_of: int
    cases: tuple = ()
    authority: str = 'none'


def _rows(value, limit):
    _require(type(value) is tuple and len(value) <= limit, 'invalid or oversized roster')
    return value


def _label(value):
    _require(type(value) is str and 0 < len(value) <= 128 and value.isprintable()
             and value.strip() == value, 'invalid label')
    return value


def _labels(values, limit):
    result = tuple(_label(x) for x in _rows(values, limit))
    _require(len(result) == len(set(result)), 'duplicate label')
    return result


def _time(value):
    _require(type(value) is int and 0 <= value < 2**63, 'invalid time')


def _status(copies, failed):
    states = {c.state for c in copies if failed.isdisjoint(c.domains)}
    # Denial applies to this route only. Global denial must cover all routes.
    for state in ('supported', 'incomplete', 'denied'):
        if state in states:
            return state
    return 'unavailable'


def assess_tiers(selection, *, now, confirm):
    """Enumerate the union of all requested depth and named loss sets.

    confirm(stage, selection, now) must independently attest the complete
    immutable roster, approval, time, epoch, states and all common dependencies
    at start and release. Use stable, bounded, non-reentrant callbacks. IDs
    imply no independence. Each component needs one surviving approved copy;
    fragments, quorums, costs, grants and repair are outside this model.

    States follow manifest, catalog, then required payload. Payload failures
    use incomplete, denied, unavailable precedence. Inspect gaps for every
    affected component. A complete report can contain unsupported cases.
    Filter cases per owner by depth or exact named set, never by pin alone.
    Repeated named sets are idempotent per owner. Digest syntax and consistent
    bindings do not prove membership in the externally approved history.
    """
    q = selection
    _time(now)
    _require(type(q) is Selection and callable(confirm), 'expected selection and confirmation')
    incomplete = Report('incomplete', now)
    if q.approval is None or q.approval == '' or q.manifest is None or q.catalog is None:
        return incomplete
    _digest(q.head)
    for value in (q.package, q.approval, q.epoch):
        _label(value)
    _time(q.observed)
    _time(q.expires)
    _require(q.observed < q.expires, 'invalid evidence interval')
    payload = _rows(q.payload, 32)
    owners = _rows(q.owners, 16)
    if not payload or not owners or not q.observed <= now < q.expires:
        return incomplete
    components = (q.manifest, q.catalog) + payload
    domains, ids, slots = set(), set(), set()
    for item in components:
        _require(type(item) is Component and _label(item.identity) not in ids, 'invalid component')
        ids.add(item.identity)
        if not _rows(item.copies, 8):
            return incomplete
        for c in item.copies:
            _require(type(c) is Copy and _label(c.identity) not in slots, 'invalid copy')
            slots.add(c.identity)
            _require(type(c.state) is str and c.state in ('supported','denied','incomplete','unavailable'),
                     'invalid copy state')
            if c.domains is None or not _labels(c.domains, 8):
                return incomplete
            domains.update(c.domains)
    _require(len(domains) <= 16, 'domain bound')
    keys = {p.identity for p in payload}
    sources, pins, named, bindings = set(), {}, {}, {}
    depth = 0
    for index, o in enumerate(owners):
        _require(type(o) is Owner and _label(o.source) not in sources, 'invalid owner')
        sources.add(o.source)
        _require(type(o.pin) is Pin and type(o.depth) is int and 0 <= o.depth <= 3, 'invalid pin or depth')
        _digest(o.pin.generation)
        _digest(o.pin.revision)
        scope = (o.pin.generation, _label(o.pin.resource), _label(o.pin.representation))
        _require(bindings.setdefault(scope, o.pin.revision) == o.pin.revision,
                 'conflicting revisions for binding')
        required = frozenset(_labels(o.payload, 32))
        if not required or not required <= keys:
            return incomplete
        _require(pins.setdefault(o.pin, required) == required, 'conflicting pin dependencies')
        depth = max(depth, o.depth)
        for clause in _rows(o.named, 16):
            loss = _labels(clause, 8)
            if not loss or not domains.issuperset(loss):
                return incomplete
            named.setdefault(tuple(sorted(loss)), set()).add(index)
    _require(sum(comb(len(domains), i) for i in range(depth+1)) <= 512, 'scenario bound')
    cases = set(named)
    for i in range(depth+1):
        for loss in combinations(sorted(domains), i):
            _require(len(cases) < 512 or loss in cases, 'scenario bound')
            cases.add(loss)

    def attest(stage):
        if confirm(stage, q, now) is not True:
            raise PermissionError('unconfirmed recovery evidence')

    attest('start')
    results = []
    for loss in sorted(cases, key=lambda x: (len(x), x)):
        failed = frozenset(loss)
        status = {p.identity: _status(p.copies, failed) for p in components}

        def outcome(required):
            for item in (q.manifest, q.catalog):
                if status[item.identity] != 'supported':
                    return status[item.identity]
            states = {status[k] for k in required}
            return next((x for x in ('incomplete','denied','unavailable') if x in states), 'supported')

        results.append(Case(loss, outcome(keys), tuple(outcome(o.payload) for o in owners),
                            tuple((k,v) for k,v in status.items() if v != 'supported'),
                            tuple(i for i,o in enumerate(owners) if len(loss) <= o.depth),
                            tuple(sorted(named.get(loss, ())))))
    attest('release')
    return Report('complete', now, tuple(results))
