# SPDX-License-Identifier: MIT
"""One uncached stored-byte range with cumulative piece-read limits."""
from dataclasses import dataclass

from .ozmapack import CHUNK, Resource, _require
from .ozmapack_attempt_reader import _AttemptBudget, attempt_leaf_reader
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest
from .ozmapack_reader import Unavailable


@dataclass(frozen=True)
class AttemptRange:
    data: bytes
    leaf_visits: int
    attempts: int
    requested_bytes: int


def read_attempt_range(pack, expected_package, pin, offset, length, *, authorize, select,
                       authorize_target, readback, max_fetches, max_bytes,
                       max_total_fetches, max_total_bytes):
    """Read one pinned bytes range using a bare local thin catalog.

    Open read-only without blocks or cache. Branches must be local; every
    touched leaf must be external. Supply attempt_leaf_reader callbacks and
    per-leaf limits. The additional limits count all actual readback calls
    and requested piece lengths, including misses and repeated digests.
    Cumulative exhaustion raises ValueError before the next I/O. All attempted
    grants (including misses) are rechecked before release. No partial result.

    The caller authorizes the stable catalog and selection, keeps grants
    live for the operation and bounds callback work. No snapshot of external
    storage, access delegation, cache configuration or cross-call budget.
    """
    _require(type(pin) is Pin and type(expected_package) is str and pack.id == expected_package,
             'invalid pin or package')
    _digest(pin.generation)
    _digest(pin.revision)
    _require(type(max_total_fetches) is int and 0 <= max_total_fetches <= 65536
             and type(max_total_bytes) is int and 0 <= max_total_bytes <= 128 << 20,
             'invalid cumulative budget')
    if not callable(readback) or not callable(authorize_target):
        raise TypeError('expected target callbacks')
    db = pack.db

    def check_handle():
        _require(pack.db is db and not pack.writable and not db.in_transaction and pack.volume is None
                 and pack.blocks is None and pack.block_cache_info() is None, 'bare compact handle required')

    def snapshot():
        check_handle()
        return pack.head, db.execute('PRAGMA data_version').fetchone(), db.total_changes

    initial = snapshot()
    item = pack.resolve(pin.resource, pin.representation, at=pin.generation)
    _require(item.revision == pin.revision and item.kind == 'bytes', 'wrong revision or kind')
    attempts = requested = visits = 0
    used = {}

    def target(key, location, stage):
        if authorize_target(key, location, stage) is not True:
            return False
        used[key, location, stage] = None
        return True

    def charged(location, size):
        nonlocal attempts, requested
        if attempts >= max_total_fetches:
            raise _AttemptBudget('range attempt limit')
        if requested + size > max_total_bytes:
            raise _AttemptBudget('range byte limit')
        attempts += 1
        requested += size
        return readback(location, size)

    reader = attempt_leaf_reader(authorize=authorize, select=select, authorize_target=target,
                                 readback=charged, max_fetches=max_fetches, max_bytes=max_bytes)

    # Keep Resource.read's range traversal and validation. The private view
    # cannot change the caller's provider or let local leaves skip grants.
    class View:
        def __init__(self):
            self.db = db

        def _block(self, key, size, height, *, requested):
            nonlocal visits
            check_handle()
            if height:
                return pack._block(key, size, height, requested=requested)
            _require(not db.execute('SELECT 1 FROM blocks WHERE hash=?', (key,)).fetchone(),
                     'external leaf required')
            visits += 1
            raw = reader(key)
            _require(len(raw) == size <= CHUNK, 'wrong leaf size')
            return raw

    data = Resource(View(), pin.revision).read(offset, length)
    for key, location, stage in used:
        try:
            if authorize(key) is not True or authorize_target(key, location, stage) is not True:
                raise PermissionError('range access revoked')
        except Unavailable as exc:
            raise PermissionError('range access unconfirmed') from exc
    _require(initial == snapshot(), 'catalog changed during range read')
    return AttemptRange(data, visits, attempts, requested)
