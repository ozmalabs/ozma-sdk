# SPDX-License-Identifier: MIT
"""Opt-in evidence gate for measured alternatives on one small local history."""
from dataclasses import dataclass, fields
from hashlib import sha256

from .ozmapack import Package, _require
from .ozmapack_cache_projection import CacheProjection, Declaration, project_cache_claims
from .ozmapack_dependencies import dependencies
from .ozmapack_encode import prepare_leaf
from .ozmapack_plan_set import validate_plan_set
from .ozmapack_protection import Binding, Fragment, Observation, assess_scenarios, identify
from .ozmapack_requirements import Request, Requirement, project
from .ozmapack_selection_switch_comparison import Evidence, Manifest, SelectionRow, _inspect, _validate
from .ozmapack_switch_comparison import compare_switches


@dataclass(frozen=True)
class Placement:
    selection: str
    entries: tuple  # (digest, LeafPlan), once per distinct selected leaf
    bindings: tuple  # one Binding per location; incarnation is the expected attempt
    staged: tuple  # exact staged locations, including any rotations


@dataclass(frozen=True)
class Gate:
    manifest: Manifest  # includes every physical candidate
    package: str
    head: str
    owners: tuple  # ordered requirements.Request rows, including historical owners
    depths: tuple  # required loss count per owner
    scopes: tuple
    now: int
    placements: tuple


@dataclass(frozen=True)
class Submission:
    measured: Evidence
    observations: tuple  # one tuple of Observation per owner, even for shared leaves


@dataclass(frozen=True)
class Gap:
    selection: str
    owner: str
    count_gap: tuple | None
    named: tuple
    unknown: tuple


@dataclass(frozen=True)
class Result:
    outcome: str
    gaps: tuple = ()
    eligible: tuple = ()
    rows: tuple = ()
    frontier: tuple = ()
    ties: tuple = ()
    authority: str = 'none'


def _batch(rows, cap):
    _require(type(rows) is tuple and len(rows) <= cap, 'invalid or oversized evidence')
    return rows


def _assess(pack, gate, placement, submitted, inventory):
    entries = _batch(placement.entries, 16)
    if len(entries) < len(inventory.blocks):
        return None
    checked = validate_plan_set(entries, scope='domain', max_entries=16, max_locations=128)
    plans = checked.plans
    _require(len(plans) == len(entries) and plans.keys() == inventory.blocks.keys(), 'inexact plans')
    parts, fragments = {}, {}
    for key, plan in plans.items():
        pieces = prepare_leaf(key, pack.block(key), plan=plan)
        parts.update(pieces)
        for group in plan.groups:
            for index, loc in enumerate(group.slots):
                fragments[loc] = Fragment(group.identity, 'xor', 2, 3, index,
                                          sha256(pieces[loc]).hexdigest())
    bindings = _batch(placement.bindings, 128)
    if len(bindings) < len(parts) or any(b is None for b in bindings):
        return None
    _require(all(type(b) is Binding for b in bindings), 'invalid binding')
    by_id = {b.identity: b for b in bindings}
    _require(len(by_id) == len(bindings) and by_id.keys() == parts.keys(), 'inexact dependencies')
    if any(b.domains is None for b in bindings):
        return None
    staged = _batch(placement.staged, 128)
    _require(len(set(staged)) == len(staged) and set(staged) <= parts.keys(), 'invalid staging')
    inv = submitted.measured.inventory
    _require((inv.raw, inv.union_slots, inv.union_bytes, inv.staged_slots, inv.staged_bytes) ==
             (sum(d.block_bytes for d in inventory.blocks.values()), len(parts),
              sum(map(len, parts.values())), len(staged), sum(len(parts[k]) for k in staged)),
             'inventory differs from plan')
    rows = _batch(submitted.observations, len(gate.owners))
    if len(rows) != len(gate.owners):
        return None
    gaps, physical = [], {}
    for i, (owner, depth, observations) in enumerate(zip(gate.owners, gate.depths, rows)):
        pin = owner.pin
        block = identify(pack, pin.resource, at=pin.generation, expected=pin.revision,
                         rep=pin.representation)
        plan = plans[block.digest]
        slots = plan.copies + tuple(s for g in plan.groups for s in g.slots)
        if observations is None or len(_batch(observations, 32)) < len(slots):
            return None
        if any(o is None for o in observations):
            return None
        _require(len(observations) == len(slots), 'extra observation')
        for loc, obs in zip(slots, observations):
            _require(type(obs) is Observation and obs.block == block and obs.binding == obs.slot == loc
                     and obs.incarnation == by_id[loc].incarnation and obs.fragment == fragments.get(loc),
                     'wrong target or encoding')
            # Locations are unique across this placement's complete plan set.
            # Unknown is not a physical assertion. Never transfer support
            # between owners, even when their live evidence agrees.
            _require(type(obs.observed) is int and type(obs.expires) is int, 'invalid observation time')
            if obs.observed <= gate.now < obs.expires:
                _require(physical.setdefault((loc, 'role'), obs.role) == obs.role,
                         'conflicting physical roles')
                if obs.state != 'unknown':
                    _require(physical.setdefault((loc, 'state'), obs.state) == obs.state,
                             'conflicting physical states')
        report = assess_scenarios(pack, gate.package, gate.owners, scopes=gate.scopes, index=i,
                                  bindings=bindings, observations=observations, now=gate.now, losses=depth)
        counts = report['count_assessment']
        # The SDK aggregates named clauses for all equal pins. Its indexes
        # are positions in the original selection, not in report['selected'].
        named = tuple(x for x in report['named'] if i in x['requested_by'])
        unmet = tuple(x['simultaneous_losses'] for x in named if x['survival'] != 'supported')
        unknown = tuple(sorted({d for x in named for d in x['unknown_domains']}))
        if counts['survival'] != 'supported' or unmet or unknown:
            gaps.append(Gap(placement.selection, owner.requirement.source, counts['first_gap'], unmet, unknown))
    return gaps


def compare_eligible(pack, gate, submissions, *, confirm, confirm_schedule):
    """Assess all owners before ranking. No writes, authorization or execution.

    Trusted confirm(stage, gate, submissions) must independently bind the exact
    full roster, complete owner and dependency inventory, plan/attempt mapping,
    time, epoch, logical scope and evidence at start and release. Supply stable
    immutable inputs and bounded non-reentrant callbacks. confirm_schedule has
    compare_switches semantics. Only compact single-leaf resources are supported.
    Concurrent slot reports must agree on role and any asserted state.
    Missing rows withhold results. Incompatible evidence raises. An explicit
    unknown observation cannot support survival. No independence follows from IDs.
    """
    _require(type(gate) is Gate and callable(confirm) and callable(confirm_schedule), 'invalid gate')
    _require(type(gate.now) is int and 0 <= gate.now < 2**63, 'invalid assessment time')
    q = gate.manifest
    _validate(q)
    n = len(_batch(q.selections, 8))
    _batch(q.schedules, 16)
    for schedule in q.schedules:
        _batch(schedule, 16)
    owners = _batch(gate.owners, 16)
    if (not owners or len(_batch(gate.depths, 16)) != len(owners) or
            len(_batch(gate.placements, n)) != n or len(_batch(submissions, n)) != n or
            any(x is None for x in gate.placements + submissions + owners)):
        return Result('incomplete')
    _require(all(type(x) is int and 0 <= x <= 3 for x in gate.depths), 'invalid loss depth')
    if any(type(o) is Request and (o.requirement is None or
           (type(o.requirement) is Requirement and o.requirement.survive == ())) for o in owners):
        return Result('incomplete')
    _require(all(type(o) is Request and type(o.requirement) is Requirement for o in owners),
             'explicit named obligations required')
    _require(all(type(p) is Placement for p in gate.placements) and
             tuple(p.selection for p in gate.placements) == q.selections, 'wrong placement roster')
    _require(all(type(s) is Submission for s in submissions), 'invalid submission')
    _require(type(pack) is Package and pack.volume is None and not pack.writable, 'read-only compact package required')
    db = pack.db

    def snapshot():
        _require(pack.db is db and not db.in_transaction and pack.blocks is None and
                 pack.id == gate.package and pack.head == gate.head, 'changed history')
        return db.total_changes, db.execute('PRAGMA data_version').fetchone()

    initial = snapshot()

    def attest(stage):
        if confirm(stage, gate, submissions) is not True:
            raise PermissionError('unconfirmed domain selection evidence')
        _require(snapshot() == initial, 'changed catalog')

    attest('start')
    inv = dependencies(pack, [o.pin for o in owners], max_blocks=16, max_edges=0, max_memberships=16)
    _require(all(not d.height for d in inv.blocks.values()), 'only single-leaf resources supported')
    project(pack, gate.package, owners, scopes=gate.scopes)
    gaps, eligible = [], []
    for p, sub in zip(gate.placements, submissions):
        if sub.measured is None or not _inspect(q, p.selection, sub.measured):
            return Result('incomplete')
        findings = _assess(pack, gate, p, sub, inv)
        if findings is None:
            return Result('incomplete')
        gaps.extend(findings)
        if not findings:
            eligible.append(p.selection)

    # Validate receipts even for excluded candidates. Only eligible rows enter
    # the cross-selection frontier. No duplicates needed for a singleton.
    rows, trials, handles = [], {}, {}
    for sub in submissions:
        batch = sub.measured
        key = batch.request.selection
        measured = compare_switches(batch.request, batch.receipts, confirm=confirm_schedule)
        for receipt in batch.receipts:
            for run in receipt.runs:
                _require(trials.setdefault(run.fill.trial, key) == key and
                         handles.setdefault(run.handle, key) == key, 'cross-selection reuse')
        if key not in eligible:
            continue
        over = tuple(f.name for f in fields(batch.inventory)
                     if getattr(batch.inventory, f.name) > getattr(q.inventory_limits, f.name))
        rows.extend(SelectionRow(key, row.schedule, batch.inventory, row.costs, over + row.excluded_by)
                    for row in measured.rows)
    groups = {}
    for row in rows:
        if not row.excluded_by:
            groups.setdefault((row.schedule if q.same_policy else (), row.axes), []).append(row)
    best = {k for k in groups if not any(s == k[0] and a != k[1] and all(x <= y for x, y in zip(a, k[1]))
                                        for s, a in groups)}
    frontier = tuple(r for r in rows if not r.excluded_by and
                     (r.schedule if q.same_policy else (), r.axes) in best)
    ties = tuple(tuple(v) for k, v in groups.items() if k in best and len(v) > 1)
    attest('release')
    outcome = 'complete' if frontier else ('infeasible' if eligible else 'unproven')
    return Result(outcome, tuple(gaps), tuple(eligible), tuple(rows), frontier, ties)


@dataclass(frozen=True)
class CacheScope:
    scope: str
    partitions: tuple
    declarations: tuple


@dataclass(frozen=True)
class ScopedResult:
    eligibility: Result
    cache: CacheProjection | None
    authority: str = 'none'


def compare_scoped(pack, gate, submissions, cache, *, confirm, confirm_schedule):
    """Wrap compare_eligible with an independently confirmed cache scope.

    confirm(stage, gate, submissions, cache) must return literal True at
    start and release. Cache declarations are validated against the gate
    owners after start confirmation. Project claims before release so the
    final confirmation covers both calculations. Require independent proof
    of matching measurement scope, current bindings, and every historical
    owner. Claims neither enable caching nor establish durable survival.
    Incomplete evidence withholds both results. A fully assessed placement
    can remain unproven or infeasible even if retention is permitted.
    """
    _require(callable(confirm) and type(cache) is CacheScope, 'invalid scoped comparison')
    _require(type(cache.partitions) is tuple and 1 <= len(cache.partitions) <= 64
             and type(cache.declarations) is tuple and len(cache.declarations) <= 16,
             'invalid cache roster')
    projection = None

    def _confirm(stage, gate_, submissions_):
        nonlocal projection
        if stage == 'start':
            if confirm(stage, gate_, submissions_, cache) is not True:
                return False
            _require(type(cache.scope) is str and type(gate_.scopes) is tuple and cache.scope in gate_.scopes,
                     'cache scope not in gate scopes')
            _require(len(cache.declarations) == len(gate_.owners),
                     'cache declarations must match gate owners')
            _require(all(type(d) is Declaration and type(d.request) is Request and d.request == owner
                         for d, owner in zip(cache.declarations, gate_.owners)),
                     'cache declarations do not match gate owners')
            return True
        projection = project_cache_claims(
            pack, gate_.package, cache.declarations,
            scopes=gate_.scopes, scope=cache.scope, partitions=cache.partitions)
        return confirm(stage, gate_, submissions_, cache)

    result = compare_eligible(pack, gate, submissions, confirm=_confirm,
                              confirm_schedule=confirm_schedule)
    return ScopedResult(result, projection)
