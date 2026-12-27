# SPDX-License-Identifier: MIT
"""Opt-in binding of one partitioned range trial to selected local history."""
from pathlib import Path

from .ozmapack import Package, _require
from .ozmapack_cache_projection import project_cache_claims_large
from .ozmapack_schedule_live import _ranges, _snapshot, _validate_trial


def validate_cache_history(pack, path, plan, declarations, *, scopes, scope, confirm_owners,
                           max_blocks, max_edges, max_memberships, max_claims):
    """Return the exact selected CacheProjection or raise. No permission is granted.

    Use an independently verified, stable, read-only local compact source and
    its trusted thin export. confirm_owners(pack, path, plan, declarations,
    scopes, scope) must independently attest the complete ordered selection,
    policy, trial and access to inspect both catalogs before and after work.
    Unlisted owners cannot be discovered. Live read grants remain separate.
    """
    quotas = _validate_trial(plan)
    _require(quotas is not None and type(declarations) is tuple and 1 <= len(declarations) <= 128
             and type(scopes) is tuple and callable(confirm_owners), 'expected partitioned selection')
    path = Path(path).resolve(strict=True)

    def attest():
        if confirm_owners(pack, path, plan, declarations, scopes, scope) is not True:
            raise PermissionError('unconfirmed selected owners')

    def state(p):
        _require(type(p) is Package and p.path is not None and not p.writable and p.volume is None
                 and p.blocks is None and p.block_cache_info() is None and not p.db.in_transaction
                 and p.id == plan.package and p.head == plan.head, 'wrong local history')
        st = p.path.stat()
        return (p.path, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns,
                p.db, p.db.total_changes, p.db.execute('PRAGMA data_version').fetchone())

    before = state(pack)
    attest()
    initial = _snapshot(path, plan)
    _require(state(pack) == before, 'source changed during confirmation')
    view = project_cache_claims_large(pack, plan.package, declarations, scopes=scopes, scope=scope,
                                      partitions=tuple(quotas), max_blocks=max_blocks, max_edges=max_edges,
                                      max_memberships=max_memberships, max_claims=max_claims)
    _require(view.supported and view.claims == plan.claims, 'selected history claims mismatch')
    with Package.open(path) as thin:
        opened = state(thin)
        selected = set()
        for declaration, root in zip(view.declarations, view.roots):
            pin = declaration.request.pin
            item = thin.resolve(pin.resource, pin.representation, at=pin.generation)
            _require(item.revision == pin.revision and item.root == root, 'selected binding mismatch')
            selected.add(pin)
        _ranges(thin, plan, selected=selected)
        attest()
        _require(state(pack) == before and state(thin) == opened and _snapshot(path, plan) == initial,
                 'selected history changed')
    return view
