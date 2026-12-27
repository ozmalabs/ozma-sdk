# SPDX-License-Identifier: MIT
"""Opt-in comparison of measured, caller-attested protected cache runs."""
from dataclasses import dataclass, fields
from itertools import groupby

from .ozmapack_schedule_comparison import Comparison, Pass, _id, _number, _require


@dataclass(frozen=True)
class Costs:
    provider_calls: int
    provider_bytes: int
    piece_calls: int
    piece_bytes: int
    projection_bytes: int
    handles: int


@dataclass(frozen=True)
class Request:
    demand: str  # fingerprint of the ordered, positioned trace
    selection: str  # package, catalog, exact historical owners and protection
    epoch: str
    cold: tuple  # (leaf calls, leaf bytes) per ordered phase on this selection
    schedules: tuple  # ordered tuples of policy fingerprints, one per phase
    projection: int  # bytes for one complete local projection
    ceilings: Costs


@dataclass(frozen=True)
class Run:
    start: int
    stop: int  # exclusive
    policy: str
    handle: str  # caller-attested fresh handle identity
    cold: Pass
    fill: Pass  # entire interval, starting empty on one handle
    piece_calls: int
    piece_bytes: int
    start_bytes: int
    release_bytes: int


@dataclass(frozen=True)
class Receipt:
    demand: str
    selection: str
    epoch: str
    runs: tuple


@dataclass(frozen=True)
class Row:
    schedule: tuple
    costs: Costs
    excluded_by: tuple

    @property
    def axes(self):
        return tuple(getattr(self.costs, k) for k in _AXES)


_AXES = tuple(f.name for f in fields(Costs))


def _measure(q, schedule, receipt):
    _require(type(receipt) is Receipt and type(receipt.runs) is tuple)
    for key in (receipt.demand, receipt.selection, receipt.epoch):
        _id(key)
    _require((receipt.demand, receipt.selection, receipt.epoch) == (q.demand, q.selection, q.epoch))
    groups = [(key, len(tuple(group))) for key, group in groupby(schedule)]
    _require(len(receipt.runs) == len(groups))
    handles, trials = set(), set()
    pos = calls = payload = pieces = encoded = local = 0
    for r, (key, length) in zip(receipt.runs, groups):
        _require(type(r) is Run)
        _id(r.policy)
        _id(r.handle)
        _number(r.start, r.stop, r.piece_calls, r.piece_bytes, r.start_bytes, r.release_bytes)
        _require((r.start, r.stop, r.policy) == (pos, pos + length, key))
        _require(r.handle not in handles and r.start_bytes == r.release_bytes == q.projection)
        handles.add(r.handle)
        for index, obs in enumerate((r.cold, r.fill), -1):
            _require(type(obs) is Pass and type(obs.index) is int and obs.index == index)
            _id(obs.trial)
            _number(obs.calls, obs.bytes, obs.hits, obs.errors)
            _require(obs.complete is True and not obs.errors and obs.calls <= obs.bytes <= 65536 * obs.calls)
        c, f = r.cold, r.fill
        _require(c.trial == f.trial and c.trial not in trials and not c.hits)
        trials.add(c.trial)
        _require((c.calls, c.bytes) == tuple(map(sum, zip(*q.cold[pos:r.stop]))))
        _require(f.calls + f.hits == c.calls and f.hits <= c.bytes - f.bytes <= 65536 * f.hits)
        # Every run starts empty. This interface covers positive, protected leaf reads.
        _require(0 < f.calls <= r.piece_calls and r.piece_calls <= r.piece_bytes <= 65536 * r.piece_calls)
        _require(r.piece_bytes >= f.bytes)
        calls += f.calls
        payload += f.bytes
        pieces += r.piece_calls
        encoded += r.piece_bytes
        local += r.start_bytes + r.release_bytes
        pos = r.stop
    costs = Costs(calls, payload, pieces, encoded, local, len(handles))
    _number(*(getattr(costs, k) for k in _AXES))
    return Row(schedule, costs, tuple(k for k in _AXES if getattr(costs, k) > getattr(q.ceilings, k)))


def compare_switches(request, receipts, *, confirm):
    """Compare complete observations only. Invalid or missing evidence raises.

    confirm(stage, request, receipts) must independently bind the exact immutable
    batch to authorized demand, full selection, stable grant epoch and policies,
    actual handles, contiguous execution and counters at 'start' and 'release'.
    Across alternatives, either a trial ID or a handle ID binds the entire
    immutable Run, including its counterpart ID. Exact reuse is charged in
    each schedule. IDs alone prove no provenance. Include repeats explicitly.
    """
    q = request
    _require(type(q) is Request and type(receipts) is tuple and callable(confirm))
    for key in (q.demand, q.selection, q.epoch):
        _id(key)
    _require(type(q.ceilings) is Costs and type(q.cold) is tuple and 1 <= len(q.cold) <= 128)
    _number(q.projection, *(getattr(q.ceilings, k) for k in _AXES))
    _require(q.projection > 0)
    for pair in q.cold:
        _require(type(pair) is tuple and len(pair) == 2)
        _number(*pair)
        _require(0 < pair[0] <= pair[1] <= 65536 * pair[0])
    _number(*map(sum, zip(*q.cold)))
    _require(type(q.schedules) is tuple and 1 <= len(q.schedules) <= 128)
    _require(len(receipts) == len(q.schedules))
    for schedule in q.schedules:
        _require(type(schedule) is tuple and len(schedule) == len(q.cold))
        for key in schedule:
            _id(key)
    _require(len(set(q.schedules)) == len(q.schedules))

    def attest(stage):
        if confirm(stage, q, receipts) is not True:
            raise PermissionError('unconfirmed cache switch evidence')

    attest('start')
    rows = tuple(_measure(q, schedule, r) for schedule, r in zip(q.schedules, receipts))
    trials, handles = {}, {}
    for receipt in receipts:
        for run in receipt.runs:
            _require(trials.setdefault(run.fill.trial, run) == run
                     and handles.setdefault(run.handle, run) == run)
    groups = {}
    for row in rows:
        if not row.excluded_by:
            groups.setdefault(row.axes, []).append(row)
    best = {a for a in groups if not any(b != a and all(x <= y for x, y in zip(b, a)) for b in groups)}
    frontier = tuple(r for r in rows if not r.excluded_by and r.axes in best)
    ties = tuple(tuple(g) for a, g in groups.items() if a in best and len(g) > 1)
    attest('release')
    return Comparison('complete' if groups else 'infeasible', rows, frontier, ties)
