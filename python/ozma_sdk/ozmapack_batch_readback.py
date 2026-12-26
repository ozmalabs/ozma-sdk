# SPDX-License-Identifier: MIT
"""Bounded, read-only observations of staged pieces for one explicit leaf."""

from dataclasses import dataclass

from .ozmapack_readback import PieceReadback, check_staged_piece
from .ozmapack_reader import LeafPlan, Unavailable, _label, _validate


@dataclass(frozen=True)
class PieceCheck:
    location: str
    stage: str | None
    outcome: str
    source_fetches: int
    target_reads: int


@dataclass(frozen=True)
class BatchReadback:
    key: str
    plan: LeafPlan
    checks: tuple

    @property
    def all_matched(self):
        """All requested comparisons matched at their respective read times."""
        return bool(self.checks) and all(c.outcome == 'matched' for c in self.checks)


class _Budget(Exception):
    pass


def check_staged_pieces(key: str, *, plan: LeafPlan, stages, authorize, fetch, authorize_target,
                        readback, max_fetches=8, max_total_reads=288) -> BatchReadback:
    """Check copies then every D0, D1 and parity slot, with no cached results.

    stages is a dict of location -> unique attempt ID. Omitted IDs are reported
    without I/O. Callbacks obey check_staged_piece's live, separate-read contract.
    max_fetches bounds source attempts per slot. max_total_reads counts all
    source and target calls, including misses. Denial and interruption propagate.
    The result is neither an atomic snapshot nor authority to take action.
    """
    if (type(key) is not str or len(key) != 64
            or any(c not in '0123456789abcdef' for c in key)):
        raise ValueError('invalid leaf digest')
    _validate(plan)
    slots = plan.copies + tuple(loc for g in plan.groups for loc in g.slots)
    if not slots or None in slots:
        raise ValueError('complete nonempty plan required')
    if (type(max_fetches) is not int or not 1 <= max_fetches <= 32
            or type(max_total_reads) is not int or not 1 <= max_total_reads <= 1024):
        raise ValueError('invalid read limits')
    if type(stages) is not dict or len(stages) > len(slots):
        raise ValueError('invalid stages')
    stages = stages.copy()
    for loc, stage in stages.items():
        _label(loc)
        _label(stage)
        if loc not in slots:
            raise ValueError('unknown stage location')
    if len(set(stages.values())) != len(stages):
        raise ValueError('duplicate stage ID')
    if not all(callable(fn) for fn in (authorize, fetch, authorize_target, readback)):
        raise TypeError('expected readback callbacks')
    if fetch is readback:
        raise ValueError('separate target reader required')

    remaining = max_total_reads

    def check(loc, stage):
        nonlocal remaining
        sources = targets = 0
        pending = object()
        observed = pending

        def source(location, length):
            nonlocal sources, remaining
            if not remaining or sources == max_fetches:
                raise _Budget
            sources += 1
            remaining -= 1
            return fetch(location, length)

        def target(location, length):
            nonlocal targets, remaining, observed
            if not remaining:
                raise _Budget
            targets += 1
            remaining -= 1
            observed = readback(location, length)
            return observed

        # Only expected availability and comparison failures become report rows.
        # Do not mistake an exception raised by caller code for a mismatch.
        callback_failed = False

        def live(fn):
            def grant(*args):
                nonlocal callback_failed
                try:
                    return fn(*args)
                except (Unavailable, ValueError):
                    callback_failed = True
                    raise
            return grant

        try:
            # Enforce the smaller source budget in source() so it is distinct
            # from the reader's ordinary insufficient-source exception.
            check_staged_piece(key, plan=plan, location=loc, stage=stage,
                               authorize=live(authorize), fetch=source, max_fetches=32,
                               authorize_target=live(authorize_target), readback=target)
            outcome = 'matched'
        except _Budget:
            outcome = 'total_limit' if not remaining else 'source_limit'
        except Unavailable:
            if callback_failed:
                raise
            outcome = 'target_unavailable' if targets else 'source_unavailable'
        except ValueError:
            if callback_failed or observed is pending:
                raise
            same = (type(observed) is PieceReadback and type(observed.key) is str
                    and type(observed.location) is str and type(observed.stage) is str
                    and (observed.key, observed.location, observed.stage) == (key, loc, stage))
            outcome = 'mismatch' if same else 'wrong_identity'
        return PieceCheck(loc, stage, outcome, sources, targets)

    rows = []
    for loc in slots:
        stage = stages.get(loc)
        if stage is None:
            rows.append(PieceCheck(loc, None, 'missing_stage', 0, 0))
        elif not remaining:
            rows.append(PieceCheck(loc, stage, 'total_limit', 0, 0))
        else:
            rows.append(check(loc, stage))
    return BatchReadback(key, plan, tuple(rows))
