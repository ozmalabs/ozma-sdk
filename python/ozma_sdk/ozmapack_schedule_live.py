# SPDX-License-Identifier: MIT
"""Complete thin Resource.read passes for one authorized ordered phase."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from .ozmapack import CHUNK, Package, _id, _require
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest
from .ozmapack_schedule_comparison import Pass


@dataclass(frozen=True)
class RangeTrial:
    package: str
    head: str
    catalog: str  # trusted SHA-256 of the closed, standalone thin SQLite file
    trial: str  # trusted phase and cache trial fingerprint
    demands: tuple  # ordered (Pin, offset, length) triples
    warm: int
    cache_bytes: int
    max_accesses: int
    max_leaf_bytes: int
    partitions: tuple | None = None  # ordered (name, byte quota) pairs
    claims: tuple | None = None  # all (leaf digest, name or None) references

def _quotas(plan):
    if plan.partitions is None and plan.claims is None:
        return None
    _require(type(plan.partitions) is tuple and 1 <= len(plan.partitions) <= 64
             and type(plan.claims) is tuple and len(plan.claims) <= 65536, 'invalid range partitions')
    quotas = {}
    for pair in plan.partitions:
        _require(type(pair) is tuple and len(pair) == 2, 'invalid range partition')
        name, size = pair
        _id(name)
        _require(name not in quotas and type(size) is int and 0 <= size <= plan.cache_bytes,
                 'invalid range quota')
        quotas[name] = size
    _require(sum(quotas.values()) <= plan.cache_bytes, 'range partition budget exceeded')
    for pair in plan.claims:
        _require(type(pair) is tuple and len(pair) == 2, 'invalid range claim')
        _digest(pair[0])
        if pair[1] is not None:
            _id(pair[1])
    return quotas


def _snapshot(path, plan):
    st = path.stat()
    _require(0 < st.st_size <= 32 << 20 and not any(
        Path(str(path) + suffix).exists() for suffix in ('-wal', '-shm', '-journal')),
        'expected stable thin catalog')
    with path.open('rb') as f:
        data = f.read(st.st_size + 1)
    _require(len(data) == st.st_size and data.startswith(b'SQLite format 3\0')
             and sha256(data).hexdigest() == plan.catalog, 'wrong catalog history')
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _ranges(pack, plan, *, selected=None):
    # Inspect local branches only. Keep every requested leaf occurrence in order.
    accesses = total = nodes = logical = 0
    repeats = plan.warm + 2
    result = []

    def visit(key, size, height, offset, length):
        nonlocal accesses, total, nodes
        nodes += 1
        _require(nodes * repeats <= 65536, 'range node limit')
        _digest(key)
        if not height:
            _require(0 < size <= CHUNK and pack.db.execute(
                'SELECT 1 FROM blocks WHERE hash=?', (key,)).fetchone() is None,
                'expected external range leaf')
            accesses += repeats
            total += size * repeats
            _require(accesses <= plan.max_accesses and total <= plan.max_leaf_bytes,
                     'range work limit')
            leaves.append((key, size))
            return
        for child, n in pack._block(key, size, height):
            if offset < n:
                take = min(n - offset, length)
                visit(child, n, height - 1, offset, take)
                length -= take
                if not length:
                    return
            offset = max(0, offset - n)
        raise ValueError('incomplete range tree')

    for demand in plan.demands:
        _require(type(demand) is tuple and len(demand) == 3, 'invalid demand')
        pin, offset, length = demand
        _require(type(pin) is Pin and type(offset) is int and 0 <= offset < 1 << 63
                 and type(length) is int and 0 <= length <= 8 << 20, 'invalid range')
        _digest(pin.generation)
        _digest(pin.revision)
        _id(pin.resource)
        _id(pin.representation)
        _require(selected is None or pin in selected, 'unselected demand pin')
        item = pack.resolve(pin.resource, pin.representation, at=pin.generation)
        _require(item.kind == 'bytes' and item.revision == pin.revision
                 and offset + length <= item.size, 'wrong pin or clipped range')
        logical += length * repeats
        _require(logical <= 128 << 20, 'logical range limit')
        leaves = []
        if length:
            visit(item.root, item.size, item.height, offset, length)
        result.append(tuple(leaves))
    return tuple(result)


def _validate_trial(plan, *, demand_limit=128):
    _require(type(plan) is RangeTrial and type(plan.demands) is tuple
             and 1 <= len(plan.demands) <= demand_limit, 'invalid range trial')
    _id(plan.package)
    for key in (plan.head, plan.catalog, plan.trial):
        _digest(key)
    for n, cap in ((plan.warm, 8), (plan.cache_bytes, 32 << 20),
                   (plan.max_accesses, 65536), (plan.max_leaf_bytes, 128 << 20)):
        _require(type(n) is int and 0 <= n <= cap, 'invalid range limit')
    return _quotas(plan)

def measure_schedule_passes(path, plan, *, confirm, authorize, fetch, admit):
    """Return (-1 cold, 0 fill, 1..warm) Pass records or raise without a prefix.

    Requires a trusted stable local thin catalog, fixed provider and cache policy.
    confirm(path, plan) attests the exact history, trace, trial and callback scope.
    authorize(pin, key) checks live access and origin presence; fetch(key) returns
    a whole leaf. admit(pin, key, size) permits retention only. Callbacks must be
    bounded and non-reentrant. Access and leaf-byte limits count hits too.

    Omit partitions and claims together for one quota. Otherwise bind the
    exact quotas and complete per-reference claims into the trusted trial
    fingerprint and both confirmations. Unknown, absent, None or conflicting
    claims bypass retention. Each partition evicts independently on one handle.
    """
    return _measure_schedule_passes(path, plan, confirm=confirm, authorize=authorize, fetch=fetch,
                                    admit=admit, demand_limit=128)


def _measure_schedule_passes(path, plan, *, confirm, authorize, fetch, admit, demand_limit):
    quotas = _validate_trial(plan, demand_limit=demand_limit)
    _require(all(callable(f) for f in (confirm, authorize, fetch, admit)), 'missing range callback')
    path = Path(path).resolve(strict=True)

    def attest():
        if confirm(path, plan) is not True:
            raise PermissionError('unconfirmed range trial')

    attest()
    initial = _snapshot(path, plan)
    active = False
    seen = {}

    def grant(pin, key):
        if authorize(pin, key) is not True:
            raise PermissionError('range access denied')

    def access(key):
        nonlocal position
        _require(active and position < len(expected) and expected[position][0] == key,
                 'unrelated range traffic')
        grant(pin, key)
        seen[pin, key] = None
        position += 1
        return True

    def origin(key):
        nonlocal calls, transferred, last_fetch
        if index == -1:
            access(key)
        _require(active and position > last_fetch and expected[position-1][0] == key,
                 'unexpected range fetch')
        last_fetch = position
        raw = fetch(key)
        _require(type(raw) is bytes and len(raw) == expected[position-1][1], 'wrong leaf size')
        calls += 1
        transferred += len(raw)
        return raw

    # No reader handle is supplied by or exposed to callbacks.
    index = -1
    with Package.open(path, blocks=origin) as cold, Package.open(path, blocks=origin) as cached:
        def state():
            values = []
            for p in (cold, cached):
                _require(p.path == path and p.id == plan.package and p.head == plan.head
                         and not p.writable and p.volume is None and p.blocks is origin
                         and not p.db.in_transaction, 'wrong range catalog')
                values.append((p.db, p.db.total_changes, p.db.execute('PRAGMA data_version').fetchone()))
            return values

        before = state()
        ranges = _ranges(cold, plan)
        _require(state() == before, 'catalog changed during preflight')
        cached.enable_block_cache(max_bytes=plan.cache_bytes, authorize=access,
                                  partitions=quotas, claims=plan.claims,
                                  admit=lambda key, size: admit(pin, key, size))
        results = []
        expected_calls = sum(map(len, ranges))
        expected_bytes = sum(n for group in ranges for _, n in group)
        for index in range(-1, plan.warm + 1):
            p = cold if index == -1 else cached
            info = cached.block_cache_info()
            traffic = cached.block_cache_traffic()
            calls = transferred = 0
            for (pin, offset, length), expected in zip(plan.demands, ranges):
                item = p.resolve(pin.resource, pin.representation, at=pin.generation)
                _require(item.revision == pin.revision and item.kind == 'bytes', 'changed pin')
                position = last_fetch = 0
                active = True
                try:
                    data = item.read(offset, length)
                finally:
                    active = False
                _require(type(data) is bytes and len(data) == length and position == len(expected),
                         'incomplete range observation')
            hits = expected_calls - calls
            saved = expected_bytes - transferred
            end = cached.block_cache_info()
            totals = cached.block_cache_traffic()
            _require(end['errors'] == 0 and hits == end['hits'] - info['hits']
                     and saved == totals['cached_leaf_bytes'] - traffic['cached_leaf_bytes']
                     and hits <= saved <= CHUNK * hits, 'inconsistent range hits')
            if index == -1:
                _require(hits == saved == 0 and info == end and traffic == totals, 'invalid cold control')
            else:
                _require(calls == end['fetches'] - info['fetches']
                         and transferred == totals['provider_bytes'] - traffic['provider_bytes'],
                         'inconsistent range fetches')
            _require(state() == before, 'catalog changed during range replay')
            results.append(Pass(index, calls, transferred, 0, True, plan.trial, hits))
        for pin, key in seen:
            grant(pin, key)
        attest()
        _require(state() == before and _snapshot(path, plan) == initial
                 and end == cached.block_cache_info() and totals == cached.block_cache_traffic(),
                 'range history or counters changed')
        return tuple(results)
