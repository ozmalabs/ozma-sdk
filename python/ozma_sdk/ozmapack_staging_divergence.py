# SPDX-License-Identifier: MIT
"""Live comparison of declared attempt changes with fresh target observations."""
from dataclasses import dataclass

from .ozmapack import _require
from .ozmapack_attempt_staging import estimate_attempt_staging_maximum
from .ozmapack_recovery_accounting import account_recovery, account_recovery_maximum


@dataclass(frozen=True)
class StagingDivergence:
    package_id: str
    head: str
    scope: str
    baseline_pins: tuple
    current_pins: tuple
    predicted_unconfirmed: tuple  # TargetObservation rows in recovery order
    predicted_matched: tuple
    unexpected_unconfirmed: tuple  # unchanged retained targets only
    authority: str = 'none'


def _snapshot_rows(rows, cap):
    _require(type(rows) in (list, tuple) and 1 <= len(rows) <= cap, 'invalid selection')
    return tuple(rows)


def diagnose_staging_divergence(pack, expected_package, *, expected_head, scope,
        baseline_pins, current_pins, baseline_entries, union_entries, baseline_attempts,
        union_attempts, authorize, original, authorize_target, readback,
        max_blocks, max_edges, max_memberships, max_baseline_entries, max_baseline_locations,
        max_baseline_piece_bytes, max_union_entries, max_union_locations, max_union_piece_bytes,
        max_staged_locations, max_staged_bytes, max_reads, max_bytes):
    """Estimate and observe one trusted selection; never join saved reports.

    Use stable grants and a stable local catalog. Supply ordered pairs before
    dict conversion. Two inventory walks use the same per-walk ceilings.
    Independent plan ceilings apply to both sides, including repeated rows.
    Up to 8192 union declarations use standard recovery (73728 reads and
    73728 * CHUNK bytes maximum); larger selections use maximum recovery.
    Only the recovery pass reads targets. Incomplete observations raise.
    Matches do not prove a write occurred or authorize replacement.
    """
    baseline = _snapshot_rows(baseline_pins, 128)
    current = _snapshot_rows(current_pins, 128)
    baseline_entries = _snapshot_rows(baseline_entries, 32768)
    baseline_attempts = _snapshot_rows(baseline_attempts, 65536)
    entries = _snapshot_rows(union_entries, 32768)
    attempts = _snapshot_rows(union_attempts, 65536)
    db, volume = pack.db, pack.volume
    initial_serial = volume.serial if volume is not None else None

    def snapshot():
        _require(pack.db is db and pack.volume is volume and not db.in_transaction and
                 pack.blocks is None and (volume is None or volume.provider is None),
                 'committed local package required')
        _require(type(expected_head) is str and pack.head == expected_head and
                 type(expected_package) is str and pack.id == expected_package, 'wrong catalog')
        if volume is not None:
            _require(volume.latest()[0] == volume.serial == initial_serial, 'stale volume')
        return db.execute('PRAGMA data_version').fetchone(), db.total_changes

    initial = snapshot()
    common = dict(scope=scope, max_blocks=max_blocks, max_edges=max_edges, max_memberships=max_memberships)
    estimate = estimate_attempt_staging_maximum(pack, expected_package, **common,
        baseline_pins=baseline, current_pins=current, baseline_entries=baseline_entries,
        union_entries=entries, baseline_attempts=baseline_attempts, union_attempts=attempts,
        max_baseline_entries=max_baseline_entries, max_baseline_locations=max_baseline_locations,
        max_baseline_piece_bytes=max_baseline_piece_bytes, max_union_entries=max_union_entries,
        max_union_locations=max_union_locations, max_union_piece_bytes=max_union_piece_bytes,
        max_staged_locations=max_staged_locations, max_staged_bytes=max_staged_bytes)
    history = estimate.delta.history
    coverage = history.coverage
    _require((coverage.package_id, coverage.scope, coverage.pins, history.baseline_count) ==
             (expected_package, scope, baseline + current, len(baseline)), 'different estimate selection')
    fresh, retained = estimate.delta.fresh, estimate.delta.retained
    rotated = set(estimate.rotated)
    del estimate, history, coverage
    _require(snapshot() == initial, 'catalog changed during estimate')
    # The estimator already checked both frozen plans against their own
    # ceilings. Dispatch on raw union count, never on the caller's ceiling.
    recovery = account_recovery
    limits = {}
    if len(entries) > 8192:
        recovery = account_recovery_maximum
        limits = dict(max_entries=max_union_entries, max_locations=max_union_locations,
                      max_piece_bytes=max_union_piece_bytes)
    report = recovery(pack, expected_package, baseline + current, entries, **common,
        expected_head=expected_head, attempts=attempts, authorize=authorize, original=original,
        authorize_target=authorize_target, readback=readback, max_reads=max_reads, max_bytes=max_bytes,
        **limits)
    _require(report.complete, 'incomplete recovery observation')
    _require((report.package_id, report.head, report.scope, report.pins) ==
             (expected_package, expected_head, scope, baseline + current), 'different recovery selection')
    remaining = dict(attempts)  # uniqueness and exact coverage validated before readback
    before = dict(baseline_attempts)
    pending, matched, unexpected = [], [], []
    for row in report.targets:
        loc = row.location
        _require(loc in remaining and remaining.pop(loc) == row.stage and
                 row.piece == fresh.get(loc, retained.get(loc)) and row.outcome in
                 ('matched', 'target_unavailable', 'wrong_identity', 'mismatch'), 'different recovery target')
        predicted = before.get(loc) != row.stage
        _require(predicted == (loc in fresh or loc in rotated), 'different attempt transition')
        if predicted:
            (matched if row.outcome == 'matched' else pending).append(row)
        elif row.outcome != 'matched':
            unexpected.append(row)
    _require(not remaining and snapshot() == initial, 'incomplete selection or catalog changed')
    return StagingDivergence(expected_package, expected_head, scope, baseline, current,
                             tuple(pending), tuple(matched), tuple(unexpected))
