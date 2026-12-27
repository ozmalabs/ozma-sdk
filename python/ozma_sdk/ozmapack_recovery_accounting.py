# SPDX-License-Identifier: MIT
"""Outstanding declared payload from one fresh, authorized, read-only scrub."""

from dataclasses import dataclass

from .ozmapack import _require
from .ozmapack_plan_scrub import scrub_plans_large, scrub_plans_maximum
from .ozmapack_reader import _label
from .ozmapack_transition_plans import Piece, _pieces


@dataclass(frozen=True)
class TargetObservation:
    location: str
    stage: str  # expected attempt ID
    piece: Piece  # expected digest, role, group and encoded length
    outcome: str  # matched, target_unavailable, wrong_identity or mismatch


@dataclass(frozen=True)
class RecoveryAccounting:
    package_id: str
    head: str
    scope: str
    pins: tuple
    targets: tuple  # empty on incomplete observations
    confirmed_bytes: int | None
    missing_bytes: int | None
    conflicting_bytes: int | None
    reason: str | None
    authority: str = 'none'

    @property
    def complete(self):
        return self.reason is None

    @property
    def unconfirmed_count(self):
        """Distinct targets without a match, including empty pieces; None if incomplete."""
        if not self.complete:
            return None
        return sum(row.outcome != 'matched' for row in self.targets)

    @property
    def all_matched(self):
        """Every target in a nonempty, complete observation matched at read time."""
        return bool(self.targets) and self.unconfirmed_count == 0

    @property
    def outstanding_bytes(self):
        return self.missing_bytes + self.conflicting_bytes if self.complete else None


def account_recovery(pack, expected_package, pins, entries, *, expected_head, scope, attempts,
                     authorize, original, authorize_target, readback, max_reads, max_bytes,
                     max_blocks, max_edges, max_memberships):
    """Observe each distinct target once for an explicit, caller-authorized selection.

    attempts is a list/tuple of (location, expected stage) pairs, before dict
    conversion. Supply all owners and attempts, including unwritten targets.
    Use trusted stable local catalogs, independent originals and uncached
    readback of identity and bytes together. Raise Unavailable from readback
    only for authorized absence; propagate transport failures and revocation.
    Keep grants stable throughout. External callback work is caller-bounded.

    Complete means every target was observed, including conflicts and misses.
    Check all_matched for confirmation: an absent empty piece costs zero
    outstanding bytes. Byte totals use expected lengths including padding.
    Observations are point-in-time evidence only; no writes, retries,
    reservations or grants.
    """
    return _account(pack, expected_package, pins, entries, expected_head, scope, attempts,
                    authorize, original, authorize_target, readback, max_reads, max_bytes,
                    max_blocks, max_edges, max_memberships, None)


def account_recovery_maximum(pack, expected_package, pins, entries, *, expected_head, scope,
                             attempts, authorize, original, authorize_target, readback,
                             max_reads, max_bytes, max_blocks, max_edges, max_memberships,
                             max_entries, max_locations, max_piece_bytes):
    """Account for 8193–32768 declarations using one fresh maximum scrub.

    Supply account_recovery's stable catalog, grants and independent readers.
    All eight budgets are explicit. Original reads count against scrub limits;
    byte totals cover target pieces only. Incomplete observations withhold
    rows and totals. Use all_matched to include zero-byte targets.
    """
    return _account(pack, expected_package, pins, entries, expected_head, scope, attempts,
                    authorize, original, authorize_target, readback, max_reads, max_bytes,
                    max_blocks, max_edges, max_memberships,
                    dict(max_entries=max_entries, max_locations=max_locations,
                         max_piece_bytes=max_piece_bytes))


def _account(pack, expected_package, pins, entries, expected_head, scope, attempts,
             authorize, original, authorize_target, readback, max_reads, max_bytes,
             max_blocks, max_edges, max_memberships, plan_limits):
    lower, upper = (1, 8192) if plan_limits is None else (8193, 32768)
    _require(type(entries) in (list, tuple) and lower <= len(entries) <= upper, 'invalid entries')
    entries = tuple(entries)
    _require(type(attempts) in (list, tuple) and len(attempts) <= 65536, 'invalid attempts')
    stages = {}
    for pair in tuple(attempts):
        _require(type(pair) is tuple and len(pair) == 2, 'invalid attempt')
        loc, stage = pair
        _label(loc)
        _label(stage)
        _require(loc not in stages, 'duplicate target')
        stages[loc] = stage

    db, volume = pack.db, pack.volume

    def snapshot():
        _require(pack.db is db and pack.volume is volume and not db.in_transaction and pack.blocks is None
                 and (volume is None or volume.provider is None), 'committed local package required')
        _require(type(expected_head) is str and pack.head == expected_head and pack.id == expected_package,
                 'stale or wrong catalog')
        if volume is not None:
            _require(volume.latest()[0] == volume.serial, 'stale volume')
        return db.execute('PRAGMA data_version').fetchone(), db.total_changes

    initial = snapshot()
    scrub = scrub_plans_large if plan_limits is None else scrub_plans_maximum
    view = scrub(pack, expected_package, pins, entries, scope=scope, stages=stages,
        authorize=authorize, original=original, authorize_target=authorize_target, readback=readback,
        max_reads=max_reads, max_bytes=max_bytes, max_blocks=max_blocks, max_edges=max_edges,
        max_memberships=max_memberships, **(plan_limits or {}))
    _require(initial == snapshot(), 'catalog changed during scrub')
    identity = expected_package, expected_head, scope, view.coverage.pins
    if view.limit_hit or view.unchecked:
        reason = view.limit_hit or next(c.outcome for leaf in view.leaves.values()
                                        for c in leaf.checks if not c.target_reads)
        return RecoveryAccounting(*identity, (), None, None, None, reason)

    pieces, _ = _pieces(view.coverage, entries)
    rows = []
    confirmed = missing = conflicting = 0
    for key, leaf in view.leaves.items():
        for check in leaf.checks:
            piece = pieces[check.location]
            _require(piece.digest == key and stages[check.location] == check.stage, 'unexpected target')
            if check.outcome == 'matched':
                confirmed += piece.length
            elif check.outcome == 'target_unavailable':
                missing += piece.length
            else:
                _require(check.outcome in ('wrong_identity', 'mismatch'), 'inconclusive target')
                conflicting += piece.length
            rows.append(TargetObservation(check.location, check.stage, piece, check.outcome))
    _require(len(rows) == len(pieces) == len(stages) == view.target_reads
             and confirmed + missing + conflicting == view.target_bytes, 'inconsistent scrub totals')
    # A later read may have revoked access to an earlier observation.
    for row in rows:
        key = row.piece.digest
        if authorize(key) is not True or authorize_target(key, row.location, row.stage) is not True:
            raise PermissionError('recovery observation revoked')
    _require(initial == snapshot(), 'catalog changed during authorization')
    return RecoveryAccounting(*identity, tuple(rows), confirmed, missing, conflicting, None)
