# SPDX-License-Identifier: MIT
"""Bounded diagnostics for an ordered series of uncached attempt reads."""
from dataclasses import dataclass

from .ozmapack import CHUNK, _require
from .ozmapack_attempt_range import read_attempt_range
from .ozmapack_attempt_reader import _AttemptBudget
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest
from .ozmapack_reader import Unavailable


@dataclass(frozen=True)
class RangeSample:
    pin: Pin
    offset: int
    length: int
    outcome: str
    verified_bytes: int | None
    attempts: int
    requested_bytes: int
    unavailable: int


@dataclass(frozen=True)
class RangeTrace:
    package_id: str
    head: str
    outcome: str
    demand_count: int
    samples: tuple
    attempts: int
    requested_bytes: int
    authority: str = 'none'

    @property
    def unobserved(self):
        return self.demand_count - len(self.samples)


class _Stop(Exception):
    pass


def measure_range_trace(pack, expected_package, demands, *, expected_head, authorize, select,
                        authorize_target, readback, max_fetches, max_bytes, max_range_fetches,
                        max_range_bytes, max_trace_fetches, max_trace_bytes):
    """Measure (Pin, offset, length) triples. All callbacks take the pin first.

    Use read_attempt_range's trusted bare handle and stable grants. Ranges
    must be positive and entirely in bounds. All pins are checked first. Limits
    apply per leaf, per range, then across this call. Stop on first refusal
    or unavailable leaf ('failed'), or exhausted trace allowance ('incomplete').
    Samples include actual requests through the stop; later demand is unobserved.
    No payload or ranking. Denial, invalid inputs, drift and transport errors
    propagate. Only readback may signal authorized absence via Unavailable.
    unavailable counts those signals only. Requested bytes include stale,
    corrupt and missing responses. Before releasing even failed or incomplete
    diagnostics, recheck distinct pin/leaf and pin/target grants, including
    misses. This is not an atomic grant snapshot. Callback work remains
    caller-bounded.
    """
    _require(type(demands) in (tuple,list) and 1 <= len(demands) <= 128, 'invalid trace')
    demands = tuple(demands)
    _require(type(expected_package) is str and pack.id == expected_package, 'wrong package')
    _digest(expected_head)
    for value,cap in ((max_trace_fetches,65536),(max_trace_bytes,128<<20),
                      (max_range_fetches,65536),(max_range_bytes,128<<20),
                      (max_fetches,32),(max_bytes,32*CHUNK)):
        _require(type(value) is int and 0 <= value <= cap, 'invalid trace limit')
    _require(max_fetches > 0, 'invalid leaf limit')
    if not all(callable(f) for f in (authorize, select, authorize_target, readback)):
        raise TypeError('expected trace callbacks')
    db = pack.db

    def snapshot():
        _require(pack.db is db and not pack.writable and pack.volume is None and not db.in_transaction
                 and pack.blocks is None and pack.block_cache_info() is None and pack.head == expected_head,
                 'expected stable bare catalog')
        return db.execute('PRAGMA data_version').fetchone(), db.total_changes

    initial = snapshot()
    logical = 0
    for demand in demands:
        _require(type(demand) is tuple and len(demand) == 3, 'invalid demand')
        pin,offset,length = demand
        _require(type(pin) is Pin and type(offset) is int and 0 <= offset < 1<<63
                 and type(length) is int and 0 < length <= 8<<20, 'invalid range')
        _digest(pin.generation)
        _digest(pin.revision)
        logical += length
        _require(logical <= 128<<20, 'trace logical limit')
        item = pack.resolve(pin.resource,pin.representation,at=pin.generation)
        _require(item.revision == pin.revision and item.kind == 'bytes' and offset+length <= item.size,
                 'wrong binding or clipped range')
    _require(snapshot() == initial, 'catalog changed during preflight')
    calls = requested = 0
    samples = []
    leaves = {}
    targets = {}
    outcome = 'complete'
    for pin,offset,length in demands:
        start,prior = calls,requested
        misses = 0
        callback_error = None

        def invoke(fn,*args):
            nonlocal callback_error
            try:
                return fn(pin,*args)
            except (_AttemptBudget, _Stop, Unavailable) as exc:
                callback_error = exc
                raise

        def leaf(key):
            if invoke(authorize, key) is not True:
                return False
            leaves[pin, key] = None
            return True

        def target(key, loc, stage):
            if invoke(authorize_target, key, loc, stage) is not True:
                return False
            targets[pin, key, loc, stage] = None
            return True

        def fetch(loc,n):
            nonlocal calls,requested,misses,callback_error
            if calls >= max_trace_fetches:
                raise _Stop('trace attempt limit')
            if requested+n > max_trace_bytes:
                raise _Stop('trace byte limit')
            calls += 1
            requested += n
            try:
                return readback(pin,loc,n)
            except Unavailable:
                misses += 1
                raise
            except (_AttemptBudget, _Stop) as exc:
                callback_error = exc
                raise

        verified = None
        try:
            result = read_attempt_range(pack,expected_package,pin,offset,length,
                authorize=leaf,select=lambda k:invoke(select,k),
                authorize_target=target,readback=fetch,
                max_fetches=max_fetches,max_bytes=max_bytes,max_total_fetches=max_range_fetches,
                max_total_bytes=max_range_bytes)
        except (_Stop, _AttemptBudget, Unavailable) as exc:
            # A provider may itself invoke an SDK reader and raise the same type.
            if exc is callback_error:
                raise
            outcome = 'incomplete' if isinstance(exc, _Stop) else 'failed'
            reason = str(exc)
        else:
            verified,reason = len(result.data),'verified'
            _require((verified,result.attempts,result.requested_bytes) == (length,calls-start,requested-prior),
                     'inconsistent measurement')
        _require(snapshot() == initial, 'catalog changed during trace')
        samples.append(RangeSample(pin,offset,length,reason,verified,calls-start,requested-prior,misses))
        if outcome != 'complete':
            break
    for point, key in leaves:
        if authorize(point, key) is not True:
            raise PermissionError('trace leaf access revoked')
    for point, key, loc, stage in targets:
        if authorize_target(point, key, loc, stage) is not True:
            raise PermissionError('trace target access revoked')
    _require(snapshot() == initial, 'catalog changed during trace authorization')
    return RangeTrace(expected_package,expected_head,outcome,len(demands),tuple(samples),calls,requested)
