# SPDX-License-Identifier: MIT
import sqlite3
from contextlib import closing

import pytest

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK


@pytest.fixture
def thin(tmp_path):
    store = {}
    path = tmp_path / 'thin'
    with Package.create(tmp_path / 'src') as p:
        with p.workspace(expected=p.head) as w:
            w.put('pages', b'p' * 4096 + b'tail', layout='paged')
            w.put('alias', b'tail')
            w.put('empty', b'')
        p.thin(path, publish=store.__setitem__)
    return path, store


def totals(provider, cached):
    return dict(provider_bytes=provider, cached_leaf_bytes=cached)


def enable(p, store, quota=8192, admit=None):
    p.enable_block_cache(max_bytes=quota, authorize=store.__contains__,
                         admit=admit if admit is not None else lambda key, size: True)


def test_partial_ranges_snapshot_and_lifetime(thin):
    path, store = thin
    with Package.open(path, blocks=store.__getitem__) as p:
        r = p.resolve('pages')
        assert r.read(0, 1) == b'p' and p.block_cache_traffic() is None
        enable(p, store)
        assert r.read(0, 0) == r.read(4100, 1) == b''
        assert p.block_cache_traffic() == totals(0, 0)
        assert r.read(4095, 2) == b'pt'
        first = p.block_cache_traffic()
        assert first == totals(4100, 0)
        assert r.read(0, 1) == b'p'
        assert p.resolve('alias').read(0, 1) == b't'
        assert first == totals(4100, 0)
        first['provider_bytes'] = -1
        p.clear_block_cache()
        assert p.block_cache_traffic() == totals(4100, 4100)
        assert r.read(4096, 1) == b't'
        assert p.evict_block(p.resolve('alias').root)
        assert p.block_cache_traffic() == totals(4104, 4100)
        with Package.open(path, blocks=store.__getitem__) as q:
            enable(q, store)
            assert q.block_cache_traffic() == totals(0, 0)
    assert p.block_cache_traffic() is None


@pytest.mark.parametrize('quota,allow', [(0, True), (3, True), (4, False)])
def test_bypass(thin, quota, allow):
    path, store = thin
    with Package.open(path, blocks=store.__getitem__) as p:
        enable(p, store, quota, lambda key, size: allow)
        for _ in range(2):
            assert p.resolve('alias').read(1, 2) == b'ai'
        assert p.block_cache_traffic() == totals(8, 0)
        assert p.block_cache_info()['bypasses'] == 2


def test_verify_and_hydrate_bypass_warm_cache(thin, tmp_path):
    path, store = thin
    with Package.open(path, blocks=store.__getitem__) as p:
        enable(p, store)
        p.resolve('pages').read(0, 4100)
        p.resolve('alias').read(0, 1)
        assert p.block_cache_traffic() == totals(4100, 4)
        p.verify(expected=p.head)
        assert p.block_cache_traffic() == totals(8200, 4)
        p.standalone(tmp_path / 'local')
        assert p.block_cache_traffic() == totals(12300, 4)
        assert p.block_cache_info()['bypasses'] == 6  # empty leaf twice too
    with Package.open(tmp_path / 'local', blocks=store.__getitem__) as q:
        enable(q, store)
        q.resolve('pages').read(0, 4100)
        q.verify(expected=q.head)
        assert q.block_cache_traffic() == totals(0, 0)


@pytest.mark.parametrize('bad,n', [(b'nope', 4), (b'x', 1), (bytes(CHUNK + 1), CHUNK + 1),
                                   (bytearray(b'tail'), 0), (None, 0)],
                         ids=['wrong-content', 'short', 'oversize', 'mutable', 'none'])
def test_rejected_response_counts_only_exact_bytes(thin, bad, n):
    path, store = thin
    with Package.open(path, blocks=store.__getitem__) as p:
        enable(p, store)
        r = p.resolve('alias')
        store[r.root] = bad
        with pytest.raises(ValueError):
            r.read(0, 1)
        assert p.block_cache_traffic() == totals(n, 0)
        assert p.block_cache_info()['errors'] == 1 and not p.block_cache_info()['resident']


def test_denials_exceptions_and_failed_range(thin):
    path, store = thin
    calls = []
    def fetch(key):
        calls.append(key)
        if len(calls) == 2:
            raise OSError('provider unavailable')
        return store[key]

    with Package.open(path, blocks=fetch) as p:
        enable(p, store)
        r = p.resolve('pages')
        assert r.read(0, 1) == b'p'
        with pytest.raises(OSError):
            r.read(4095, 2)
        assert p.block_cache_traffic() == totals(4096, 4096)
        assert p.block_cache_info()['fetches'] == 2
        del store[calls[0]]
        with pytest.raises(PermissionError):
            r.read(0, 1)
        assert p.block_cache_traffic() == totals(4096, 4096) and len(calls) == 2


def test_corrupt_cached_value_not_counted(thin):
    path, store = thin
    with Package.open(path, blocks=store.__getitem__) as p:
        enable(p, store)
        r = p.resolve('alias')
        r.read(0, 1)
        p._thin_cache.entries[r.root] = b'nope'
        with pytest.raises(ValueError, match='corrupt cached leaf'):
            r.read(0, 1)
        assert p.block_cache_traffic() == totals(4, 0)


@pytest.mark.parametrize('phase', ['authorize', 'admit'])
def test_policy_exceptions_on_warm_leaf(thin, phase):
    path, store = thin
    warm = False

    def policy(name):
        if warm and name == phase:
            raise RuntimeError(name)
        return True

    with Package.open(path, blocks=store.__getitem__) as p:
        p.enable_block_cache(max_bytes=4, authorize=lambda key: policy('authorize'),
                             admit=lambda key, size: policy('admit'))
        r = p.resolve('alias')
        assert r.read(1, 1) == b'a'
        warm = True
        with pytest.raises(RuntimeError, match=phase):
            r.read(1, 1)
        assert p.block_cache_traffic() == totals(4, 0)
        assert not p.block_cache_info()['resident']


def test_external_branch_counts_provider_bytes_only(thin):
    path, store = thin
    with Package.open(path) as p:
        key = p.resolve('pages').root
        store[key] = p.block(key)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('DELETE FROM blocks WHERE hash=?', (key,))
    with Package.open(path, blocks=store.__getitem__) as p:
        enable(p, store)
        for _ in range(2):
            assert p.resolve('pages').read(4096, 1) == b't'
        assert p.block_cache_traffic() == totals(2 * len(store[key]) + 4, 4)
