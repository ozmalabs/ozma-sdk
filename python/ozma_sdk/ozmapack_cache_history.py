# SPDX-License-Identifier: MIT
"""Opt-in binding of one partitioned range trial to selected local history."""
from dataclasses import dataclass
from pathlib import Path

from .ozmapack import CHUNK, Package, _id, _require
from .ozmapack_cache_projection import _project, project_cache_claims_large
from .ozmapack_schedule_live import _ranges, _snapshot, _validate_trial, measure_schedule_passes

@dataclass(frozen=True)
class ProjectionCost:
    leaf_blocks: int
    leaf_bytes: int
    branch_blocks: int
    branch_bytes: int

    @property
    def blocks(self):
        return self.leaf_blocks + self.branch_blocks

    @property
    def payload_bytes(self):
        return self.leaf_bytes + self.branch_bytes


@dataclass(frozen=True)
class BudgetedPasses:
    passes: tuple
    start: ProjectionCost
    release: ProjectionCost
    authority: str = 'none'

    @property
    def projection_bytes(self):
        return self.start.payload_bytes + self.release.payload_bytes


class _ProjectionBudget:
    def __init__(self, limit):
        _require(type(limit) is int and 0 <= limit <= 2 * 32768 * CHUNK, 'invalid projection byte limit')
        self.remaining = limit
        self.costs = []

    def project(self, pack, package, declarations, *, scopes, scope, partitions,
                max_blocks, max_edges, max_memberships, max_claims):
        counts = [0, 0, 0, 0]

        def read(key, size, height):
            # Pin one SQLite snapshot for the length check and the verified
            # payload read. Never hold a transaction during a grant callback.
            db = pack.db
            db.execute('BEGIN')
            try:
                row = db.execute("SELECT CASE WHEN typeof(data)='blob' THEN length(data) END "
                                 'FROM blocks WHERE hash=?', (key,)).fetchone()
                _require(row is not None and type(row[0]) is int and 0 <= row[0] <= CHUNK,
                         'invalid projection block')
                _require(row[0] <= self.remaining, 'projection byte limit')
                self.remaining -= row[0]
                block = pack._block(key, size, height)
                i = 2 if height else 0
                counts[i] += 1
                counts[i+1] += row[0]
                return block
            finally:
                db.rollback()

        limits = (max_blocks, max_edges, max_memberships, max_claims)
        view = _project(pack, package, declarations, scopes, scope, partitions, limits, read)
        self.costs.append(ProjectionCost(*counts))
        return view


def _state(p, plan):
    _require(type(p) is Package and p.path is not None and not p.writable and p.volume is None
             and p.blocks is None and p.block_cache_info() is None and not p.db.in_transaction
             and p.id == plan.package and p.head == plan.head, 'wrong local history')
    st = p.path.stat()
    return (p.path, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns,
            p.db, p.db.total_changes, p.db.execute('PRAGMA data_version').fetchone())


def validate_cache_history(pack, path, plan, declarations, *, scopes, scope, confirm_owners,
                           max_blocks, max_edges, max_memberships, max_claims):
    """Return the exact selected CacheProjection or raise. No permission is granted.

    Use an independently verified, stable, read-only local compact source and
    its trusted thin export. confirm_owners(pack, path, plan, declarations,
    scopes, scope) must independently attest the complete ordered selection,
    policy, trial and access to inspect both catalogs before and after work.
    Unlisted owners cannot be discovered. Live read grants remain separate.
    """
    return _validate_history(pack, path, plan, declarations, scopes, scope, confirm_owners,
                             max_blocks, max_edges, max_memberships, max_claims, project_cache_claims_large)


def _validate_history(pack, path, plan, declarations, scopes, scope, confirm_owners,
                      max_blocks, max_edges, max_memberships, max_claims, project):
    quotas = _validate_trial(plan)
    _require(quotas is not None and type(declarations) is tuple and 1 <= len(declarations) <= 128
             and type(scopes) is tuple and callable(confirm_owners), 'expected partitioned selection')
    path = Path(path).resolve(strict=True)

    def attest():
        if confirm_owners(pack, path, plan, declarations, scopes, scope) is not True:
            raise PermissionError('unconfirmed selected owners')

    before = _state(pack, plan)
    attest()
    initial = _snapshot(path, plan)
    _require(_state(pack, plan) == before, 'source changed during confirmation')
    view = project(pack, plan.package, declarations, scopes=scopes, scope=scope,
                   partitions=tuple(quotas), max_blocks=max_blocks, max_edges=max_edges,
                   max_memberships=max_memberships, max_claims=max_claims)
    _require(view.supported and view.claims == plan.claims, 'selected history claims mismatch')
    with Package.open(path) as thin:
        opened = _state(thin, plan)
        selected = set()
        for declaration, root in zip(view.declarations, view.roots):
            pin = declaration.request.pin
            item = thin.resolve(pin.resource, pin.representation, at=pin.generation)
            _require(item.revision == pin.revision and item.root == root, 'selected binding mismatch')
            selected.add(pin)
        _ranges(thin, plan, selected=selected)
        attest()
        _require(_state(pack, plan) == before and _state(thin, plan) == opened and _snapshot(path, plan) == initial,
                 'selected history changed')
    return view

def measure_guarded_passes(pack, path, plan, declarations, *, scopes, scope, epoch,
                           confirm_epoch, confirm_owners, authorize, fetch, admit,
                           max_blocks, max_edges, max_memberships, max_claims):
    """Measure one partitioned trial with selected history checked at both ends.

    confirm_epoch(stage, epoch, pack, path, plan, declarations, scopes, scope)
    must independently approve the exact trial and same owner/grant epoch at
    'start' and 'release'. Use a caller-managed version covering every relevant
    change, including revocations after the last leaf check. No freshness,
    atomicity or permissions are inferred. Stable inputs and the individual
    helpers' grants remain required. Projection limits apply per validation.
    """
    return _guarded(pack, path, plan, declarations, scopes, scope, epoch, confirm_epoch,
                    confirm_owners, authorize, fetch, admit, max_blocks, max_edges,
                    max_memberships, max_claims, project_cache_claims_large)


def measure_budgeted_guarded_passes(pack, path, plan, declarations, *, scopes, scope, epoch,
                                    confirm_epoch, confirm_owners, authorize, fetch, admit,
                                    max_blocks, max_edges, max_memberships, max_claims,
                                    max_projection_bytes):
    """Guarded passes plus local block costs for both history projections.

    Same trust and grant requirements as measure_guarded_passes. Charge each
    distinct compact block once per projection against one inclusive allowance
    (0..4 GiB). Excludes SQLite metadata, physical I/O, thin preflight, catalog
    snapshots, callbacks and range traffic. A late refusal can follow live reads.
    No partial result or permission is returned on failure.
    """
    budget = _ProjectionBudget(max_projection_bytes)
    passes = _guarded(pack, path, plan, declarations, scopes, scope, epoch, confirm_epoch,
                      confirm_owners, authorize, fetch, admit, max_blocks, max_edges,
                      max_memberships, max_claims, budget.project)
    start, release = budget.costs
    return BudgetedPasses(passes, start, release)


def _guarded(pack, path, plan, declarations, scopes, scope, epoch, confirm_epoch, confirm_owners,
             authorize, fetch, admit, max_blocks, max_edges, max_memberships, max_claims, project):
    _id(epoch)
    _require(callable(confirm_epoch) and callable(confirm_owners), 'missing history confirmation')
    _require(_validate_trial(plan) is not None, 'expected partitioned trial')
    initial = _state(pack, plan)
    started = False

    def confirm(file, trial):
        nonlocal started
        def approve(stage):
            if confirm_epoch(stage, epoch, pack, file, trial, declarations, scopes, scope) is not True:
                raise PermissionError('unconfirmed trial or grant epoch')

        if not started:
            approve('start')
        _require(_state(pack, plan) == initial, 'source changed across trial')
        _validate_history(pack, file, trial, declarations, scopes, scope, confirm_owners,
                          max_blocks, max_edges, max_memberships, max_claims, project)
        if started:
            approve('release')
        started = True
        _require(_state(pack, plan) == initial, 'source changed across trial')
        return True

    return measure_schedule_passes(path, plan, confirm=confirm, authorize=authorize, fetch=fetch, admit=admit)
