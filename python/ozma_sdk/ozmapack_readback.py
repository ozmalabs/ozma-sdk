# SPDX-License-Identifier: MIT
"""Compare a fresh caller-staged piece with an independently rebuilt value."""

from dataclasses import dataclass

from .ozmapack_reader import LeafPlan, _label
from .ozmapack_rebuild import prepare_missing_piece


@dataclass(frozen=True)
class PieceReadback:
    """Identity and exact bytes observed together by the trusted target reader."""

    key: str
    location: str
    stage: str
    data: bytes


def check_staged_piece(key: str, *, plan: LeafPlan, location: str, stage: str,
                       authorize, fetch, authorize_target, readback, max_fetches: int = 8) -> None:
    """Return normally only for an exact match at the requested staging instance.

    authorize(key) and fetch(source, size) have the leaf_reader contract.
    authorize_target(key, location, stage) must explicitly grant live read access.
    readback(location, size) must make one fresh, uncached read of the complete
    staged piece and report its observed identity, including a non-reused stage
    ID. The caller must enforce source/target separation and bound each I/O.
    No writes, retries of the target, persistence or placement assertions.
    """
    _label(stage)
    if not all(callable(fn) for fn in (authorize, fetch, authorize_target, readback)):
        raise TypeError('expected readback callbacks')
    if fetch is readback:
        raise ValueError('separate target reader required')

    def granted(digest):
        return authorize(digest) is True and authorize_target(digest, location, stage) is True

    expected = prepare_missing_piece(key, plan=plan, location=location, authorize=granted,
                                     fetch=fetch, max_fetches=max_fetches)
    if not granted(key):
        raise PermissionError('readback denied')
    observed = readback(location, len(expected))
    if not granted(key):
        raise PermissionError('readback denied')
    if (type(observed) is not PieceReadback or type(observed.key) is not str
            or type(observed.location) is not str or type(observed.stage) is not str
            or (observed.key, observed.location, observed.stage) != (key, location, stage)):
        raise ValueError('stale or wrong readback identity')
    if type(observed.data) is not bytes or observed.data != expected:
        raise ValueError('staged piece mismatch')
