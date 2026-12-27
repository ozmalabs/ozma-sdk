# SPDX-License-Identifier: MIT
"""Bounded retrospective analysis of caller-confirmed OzmaPack evidence."""
from dataclasses import dataclass

from .ozmapack_dependencies import Pin


@dataclass(frozen=True)
class Trial:
    package_id: str
    workload: str
    trial_id: str


@dataclass(frozen=True)
class Binding:
    pin: Pin
    old: str  # identity of the complete old attempt map
    new: str  # identity of the complete new attempt map
    losses: tuple  # ordered named scenarios, excluding intact


@dataclass(frozen=True)
class Scope:
    trial: Trial
    start: int
    end: int
    bindings: tuple


@dataclass(frozen=True)
class Confirmation:
    trial: Trial
    pin: Pin
    stage: str
    boundary: int
    matched: bool


@dataclass(frozen=True)
class Sample:
    trial: Trial
    boundary: int
    pin: Pin
    stage: str
    grant: bool | None
    confirmation: Confirmation | None  # bound to this sample by the caller
    tests: tuple  # ordered (scenario, bool or None), intact first


@dataclass(frozen=True)
class Limits:
    boundaries: int
    samples: int
    tests: int
    states: int  # cumulative output positions before interval compression


@dataclass(frozen=True)
class Intervals:
    eligible: tuple
    unknown: tuple
    ineligible: tuple


@dataclass(frozen=True)
class History:
    old: Intervals
    new: Intervals
    instant_switch: Intervals
    sustained: Intervals


@dataclass(frozen=True)
class Analysis:
    scope: Scope
    pins: tuple  # History values in scope order
    synchronized: History
    independent_coverage: Intervals
    synchronized_coverage: Intervals
    independent_sustained: bool | None
    synchronized_sustained: bool | None

    @property
    def authority(self):
        return 'none'


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _uint(n):
    return type(n) is int and 0 <= n < 1 << 63


def _name(s):
    return type(s) is str and 1 <= len(s) <= 128 and s.isprintable() and s == s.strip()


def _trial(t):
    _check(type(t) is Trial and _name(t.package_id) and _name(t.workload)
           and _name(t.trial_id), 'invalid trial')


def _digest(s):
    return type(s) is str and len(s) == 64 and all(c in '0123456789abcdef' for c in s)


def _pin(p):
    _check(type(p) is Pin and _digest(p.generation) and _digest(p.revision)
           and _name(p.resource) and _name(p.representation), 'invalid pin')


def _preflight(scope, samples, limits):
    _check(type(limits) is Limits, 'invalid limits')
    for n, cap in ((limits.boundaries, 4096), (limits.samples, 65536),
                   (limits.tests, 524288), (limits.states, 262144)):
        _check(_uint(n) and n <= cap, 'invalid limit')
    _check(type(scope) is Scope and _uint(scope.start) and _uint(scope.end)
           and scope.start <= scope.end, 'invalid extent')
    _trial(scope.trial)
    bindings = scope.bindings
    _check(type(bindings) is tuple and 1 <= len(bindings) <= 64, 'invalid bindings')
    width = len(bindings)
    count = scope.end - scope.start + 1
    _check(count <= limits.boundaries, 'boundary limit')
    _check(2 * width * count <= limits.samples, 'sample limit')
    _check((4 * width + 6) * count <= limits.states, 'state limit')
    _check(type(samples) is tuple and len(samples) == 2 * width * count, 'incomplete grid')
    total = 0
    for i, b in enumerate(bindings):
        _check(type(b) is Binding, 'invalid binding')
        _pin(b.pin)
        _check(_name(b.old) and _name(b.new) and b.old != b.new, 'invalid stages')
        _check(all(bindings[j].pin != b.pin for j in range(i)), 'duplicate pin')
        _check(type(b.losses) is tuple and 1 <= len(b.losses) <= 16, 'invalid losses')
        for j, label in enumerate(b.losses):
            _check(_name(label) and label != 'intact' and b.losses.index(label) == j,
                   'invalid loss name')
        total += 2 * count * (1 + len(b.losses))
        _check(total <= limits.tests, 'test limit')
    # No grid-sized collection or caller callback before the entire shape is checked.
    for i, s in enumerate(samples):
        b = bindings[(i // 2) % width]
        _check(type(s) is Sample, 'invalid sample')
        _trial(s.trial)
        _pin(s.pin)
        _check(s.trial == scope.trial and s.pin == b.pin and _name(s.stage)
               and s.stage == (b.new if i % 2 else b.old) and _uint(s.boundary)
               and s.boundary == scope.start + i // (2 * width), 'wrong sample identity or order')
        _check(s.grant is None or type(s.grant) is bool, 'invalid grant')
        c = s.confirmation
        if c is not None:
            _check(type(c) is Confirmation and _uint(c.boundary) and c.boundary <= s.boundary
                   and type(c.matched) is bool, 'invalid confirmation')
            _trial(c.trial)
            _pin(c.pin)
            _check(c.trial == s.trial and c.pin == s.pin and _name(c.stage)
                   and c.stage == s.stage, 'wrong confirmation identity')
        _check(type(s.tests) is tuple and len(s.tests) == 1 + len(b.losses), 'incomplete tests')
        for j, pair in enumerate(s.tests):
            _check(type(pair) is tuple and len(pair) == 2 and _name(pair[0])
                   and pair[0] == ('intact' if not j else b.losses[j-1])
                   and (pair[1] is None or type(pair[1]) is bool), 'invalid test')


# Ordered states: known failure < unknown < confirmed success.
def _state(s):
    c = s.confirmation
    fresh = c.matched if c is not None and c.boundary == s.boundary else None
    if s.grant is False or fresh is False or any(v is False for _, v in s.tests):
        return 0
    if s.grant is None or fresh is None or any(v is None for _, v in s.tests):
        return 1
    return 2


def _intervals(start, values):
    groups = ([], [], [])
    for i, state in enumerate(values, start):
        spans = groups[state]
        if spans and spans[-1][1] == i - 1:
            spans[-1] = (spans[-1][0], i)
        else:
            spans.append((i, i))
    return Intervals(tuple(groups[2]), tuple(groups[1]), tuple(groups[0]))


def _history(start, old, new):
    prefix = 2
    instant = []
    for a, b in zip(old, new):
        instant.append(min(prefix, b))
        prefix = min(prefix, a)
    suffix = 2
    sustained = instant.copy()
    for i in range(len(new) - 1, -1, -1):
        suffix = min(suffix, new[i])
        sustained[i] = min(instant[i], suffix)
    return History(*(_intervals(start, v) for v in (old, new, instant, sustained))), max(sustained)


def analyze_cutover(scope, samples, *, limits):
    """Summarize trusted historical evidence only. No I/O, choice or grant.

    Caller attests all sample fields together, including the exact trial, pin,
    attempt map, grant, confirmation and named scenarios. Use explicit None
    for unknowns. Input order is boundary, binding, old then new.
    """
    _preflight(scope, samples, limits)
    n = scope.end - scope.start + 1
    stride = 2 * len(scope.bindings)
    shared_old, shared_new, independent = [2] * n, [2] * n, [2] * n
    possible = 2
    pins = []
    for j in range(0, stride, 2):
        old, new = [], []
        for i in range(n):
            pos = i * stride + j
            a, b = _state(samples[pos]), _state(samples[pos+1])
            old.append(a)
            new.append(b)
            shared_old[i] = min(shared_old[i], a)
            shared_new[i] = min(shared_new[i], b)
            independent[i] = min(independent[i], max(a, b))
        history, found = _history(scope.start, old, new)
        pins.append(history)
        possible = min(possible, found)
    joint, common = _history(scope.start, shared_old, shared_new)
    together = (max(a, b) for a, b in zip(shared_old, shared_new))
    truth = (False, None, True)
    return Analysis(scope, tuple(pins), joint, _intervals(scope.start, independent),
                    _intervals(scope.start, together), truth[possible], truth[common])
