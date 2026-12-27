# SPDX-License-Identifier: MIT
"""Opt-in comparison of complete protected cache schedules across selections."""
from dataclasses import dataclass, fields

from .ozmapack_schedule_comparison import Comparison, _id, _number, _require
from .ozmapack_switch_comparison import Costs, Request, compare_switches


@dataclass(frozen=True)
class Scope:
    demand: str
    history: str  # logical revision contents and all owner obligations
    protection: str  # logical protection, staging and rotation rules
    grants: str  # common authorization, provider and measurement context
    epoch: str


@dataclass(frozen=True)
class Inventory:
    raw: int
    staged_slots: int
    staged_bytes: int
    union_slots: int
    union_bytes: int


@dataclass(frozen=True)
class Manifest:
    scope: Scope
    selections: tuple  # ordered distinct physical selection fingerprints
    schedules: tuple  # exact ordered permitted policy sequences for every selection
    inventory_limits: Inventory
    traffic_limits: Costs
    same_policy: bool  # True keeps Pareto and tie comparisons within each sequence


@dataclass(frozen=True)
class Evidence:
    scope: Scope
    inventory: Inventory
    request: Request
    receipts: tuple


@dataclass(frozen=True)
class SelectionRow:
    selection: str
    schedule: tuple
    inventory: Inventory
    costs: Costs
    excluded_by: tuple

    @property
    def axes(self):
        return _values(self.inventory) + _values(self.costs)


def _values(record):
    return tuple(getattr(record, f.name) for f in fields(record))


def _scope(value):
    _require(type(value) is Scope)
    for key in _values(value):
        _id(key)


def _validate(q):
    _require(type(q) is Manifest and type(q.same_policy) is bool)
    _scope(q.scope)
    _require(type(q.inventory_limits) is Inventory and type(q.traffic_limits) is Costs)
    _number(*_values(q.inventory_limits), *_values(q.traffic_limits))
    _require(type(q.selections) is tuple and 2 <= len(q.selections) <= 16)
    for key in q.selections:
        _id(key)
    _require(len(set(q.selections)) == len(q.selections))
    _require(type(q.schedules) is tuple and 1 <= len(q.schedules) <= 128)
    for schedule in q.schedules:
        _require(type(schedule) is tuple and 1 <= len(schedule) <= 128)
        _require(len(schedule) == len(q.schedules[0]))
        for key in schedule:
            _id(key)
    _require(len(set(q.schedules)) == len(q.schedules))


def _inspect(q, key, batch):
    _require(type(batch) is Evidence and type(batch.request) is Request)
    _scope(batch.scope)
    req, inv = batch.request, batch.inventory
    for identity in (req.selection, req.demand, req.epoch):
        _id(identity)
    _require(batch.scope == q.scope and req.selection == key and req.demand == q.scope.demand
             and req.epoch == q.scope.epoch and type(req.schedules) is tuple and req.schedules == q.schedules)
    _require(type(inv) is Inventory and type(req.ceilings) is Costs and req.ceilings == q.traffic_limits)
    _number(*_values(inv))
    # Empty replicas occupy slots. Both the staged subset and its complement
    # may carry zero bytes, but a subset without slots cannot carry payload.
    _require(0 < inv.raw == req.projection and inv.union_slots > 0 and inv.union_bytes > 0
             and inv.staged_slots <= inv.union_slots and inv.staged_bytes <= inv.union_bytes
             and (inv.staged_slots > 0 or inv.staged_bytes == 0)
             and (inv.staged_slots < inv.union_slots or inv.staged_bytes == inv.union_bytes))
    _require(type(batch.receipts) is tuple and len(batch.receipts) <= len(q.schedules))
    return len(batch.receipts) == len(q.schedules) and all(r is not None for r in batch.receipts)


def compare_selections(manifest, batches, *, confirm_scope, confirm_schedule):
    """Require independent literal approval of the exact manifest and evidence.

    confirm_scope(stage, manifest, batches) must attest equivalent logical demand,
    owners, protection, grants, policy semantics, inventory, units and completeness
    against a trusted external manifest. Fingerprints do not establish equivalence.
    Trial and handle IDs must be unique across selections. Same-policy mode
    compares only identical ordered policy sequences. The full matrix is still
    required. confirm_schedule is the per-selection compare_switches callback. Use stable
    immutable evidence and non-reentrant confirmations. Missing candidates withhold
    every row. Malformed or incompatible evidence raises. No execution or forecast.
    """
    q = manifest
    _validate(q)
    _require(callable(confirm_scope) and callable(confirm_schedule))
    _require(type(batches) is tuple and len(batches) <= len(q.selections))
    if len(batches) != len(q.selections) or any(b is None for b in batches):
        return Comparison('incomplete')
    complete = [_inspect(q, key, batch) for key, batch in zip(q.selections, batches)]
    if not all(complete):
        return Comparison('incomplete')

    def attest(stage):
        if confirm_scope(stage, q, batches) is not True:
            raise PermissionError('unconfirmed selection equivalence or candidate set')

    attest('start')
    rows, trials, handles = [], {}, {}
    for batch in batches:
        req, inv = batch.request, batch.inventory
        admitted = compare_switches(req, batch.receipts, confirm=confirm_schedule)
        _require(admitted.outcome in ('complete', 'infeasible') and admitted.authority == 'none'
                 and len(admitted.rows) == len(q.schedules))
        for receipt in batch.receipts:
            for run in receipt.runs:
                _require(trials.setdefault(run.fill.trial, req.selection) == req.selection
                         and handles.setdefault(run.handle, req.selection) == req.selection)
        excluded = tuple(f.name for f in fields(inv)
                         if getattr(inv, f.name) > getattr(q.inventory_limits, f.name))
        # Keep all rows. A local cross-policy frontier can hide a same-policy result.
        for row in admitted.rows:
            rows.append(SelectionRow(req.selection, row.schedule, inv, row.costs, excluded + row.excluded_by))

    groups = {}
    for row in rows:
        if not row.excluded_by:
            bucket = row.schedule if q.same_policy else ()
            groups.setdefault(bucket, {}).setdefault(row.axes, []).append(row)
    keep, ties = set(), []
    for points in groups.values():
        for point, equal in points.items():
            if any(other != point and all(a <= b for a, b in zip(other, point)) for other in points):
                continue
            keep.update(equal)
            if len(equal) > 1:
                ties.append(tuple(equal))
    frontier = tuple(row for row in rows if row in keep)
    attest('release')
    return Comparison('complete' if frontier else 'infeasible', tuple(rows), frontier, tuple(ties))
