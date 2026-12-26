# SPDX-License-Identifier: MIT
"""Read-only staged-piece comparison against an independently supplied original."""

from .ozmapack_batch_readback import BatchReadback, PieceCheck
from .ozmapack_encode import prepare_leaf
from .ozmapack_readback import PieceReadback
from .ozmapack_reader import LeafPlan, Unavailable, _label


def check_staged_from_source(key: str, original: bytes, *, plan: LeafPlan, stages,
                             authorize, authorize_target, readback, max_total_reads=32) -> BatchReadback:
    """Check staged bytes without fetching sibling pieces, even for a sole copy.

    The caller supplies an authorized independent original and trusted leaf ID.
    readback(location, size) must freshly observe identity and full bytes together.
    Both grants must be live before and after each attempted target read. Only
    Unavailable from readback denotes authorized absence. No retries or writes.
    Matches do not establish source independence, freshness or persistence.
    """
    if type(max_total_reads) is not int or not 1 <= max_total_reads <= 32:
        raise ValueError('invalid read limit')
    if not all(callable(fn) for fn in (authorize, authorize_target, readback)):
        raise TypeError('expected readback callbacks')
    if type(stages) is not dict or len(stages) > 32:
        raise ValueError('invalid stages')
    stages = stages.copy()
    expected = prepare_leaf(key, original, plan=plan)
    for loc, stage in stages.items():
        _label(loc)
        _label(stage)
        if loc not in expected:
            raise ValueError('unknown stage location')
    if len(set(stages.values())) != len(stages):
        raise ValueError('duplicate stage ID')

    def require_access(loc, stage):
        if authorize(key) is not True or authorize_target(key, loc, stage) is not True:
            raise PermissionError('readback denied')

    def compare(loc, stage, data):
        require_access(loc, stage)
        try:
            observed = readback(loc, len(data))
        except Unavailable:
            require_access(loc, stage)
            return 'target_unavailable'
        require_access(loc, stage)
        if (type(observed) is not PieceReadback or type(observed.key) is not str
                or type(observed.location) is not str or type(observed.stage) is not str
                or (observed.key, observed.location, observed.stage) != (key, loc, stage)):
            return 'wrong_identity'
        if type(observed.data) is not bytes or observed.data != data:
            return 'mismatch'
        return 'matched'

    remaining = max_total_reads
    rows = []
    for loc, data in expected.items():
        stage = stages.get(loc)
        if stage is None:
            rows.append(PieceCheck(loc, None, 'missing_stage', 0, 0))
        elif not remaining:
            rows.append(PieceCheck(loc, stage, 'total_limit', 0, 0))
        else:
            remaining -= 1
            rows.append(PieceCheck(loc, stage, compare(loc, stage, data), 0, 1))
    return BatchReadback(key, plan, tuple(rows))
