# SPDX-License-Identifier: MIT
"""Read real thin SQLite catalogs; the origin and grants are in memory."""
import pytest

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK


class Store:
    def __init__(self):
        self.data = {}
        self.fetches = []
        self.checks = []
        self.denied = set()
        self.bypass = set()

    def fetch(self, key):
        self.fetches.append(key)
        if key in self.denied:
            raise PermissionError
        return self.data[key]

    def live(self, key):
        self.checks.append(key)
        return key not in self.denied and key in self.data

    def admit(self, key, size):
        return key not in self.bypass

    def enable(self, p, quota=8):
        p.enable_block_cache(max_bytes=quota, authorize=self.live, admit=self.admit)


@pytest.fixture
def thin(tmp_path):
    store = Store()
    path = tmp_path / 'thin'
    with Package.create(tmp_path / 'source', package_id='test') as src:
        with src.workspace(expected=src.head) as w:
            for name in 'abc':
                w.put(name, name.encode() * 4)
            w.put('alias', b'aaaa', rep='alt')
            w.put('pages', b'p' * 8192 + b'tail', layout='paged')
            w.put('stream', b's' * CHUNK + b'tail')
            w.put('empty', b'')
        old = src.head
        with src.workspace(expected=old) as w:
            w.put('a', b'new!')
            w.clone('clone', src.resolve('b'))
        src.thin(path, publish=store.data.__setitem__)
    return path, store, old


def test_duplicates_history_and_local_boundary(thin):
    path, store, old = thin
    before = path.read_bytes()
    with Package.open(path, blocks=store.fetch) as p:
        store.enable(p)
        prior = p.resolve('a', at=old)
        assert prior.read(1, 1) == b'a'
        assert p.resolve('alias', 'alt').read(0, 4) == b'aaaa'
        assert p.resolve('a').read(0, 4) == b'new!'
        assert prior.read(0, 4) == b'aaaa'
        assert p.resolve('empty').read(0, 1) == b''
        assert len(store.fetches) == 2 and len(store.checks) == 4
        info = p.block_cache_info()
        assert info['resident'] == (p.resolve('a').root, prior.root)
        assert (info['hits'], info['misses'], info['resident_bytes']) == (2, 2, 8)
        with pytest.raises(KeyError):
            p.block(prior.root)
        info['resident_bytes'] = 0
        assert p.block_cache_info()['resident_bytes'] == 8
    assert p.block_cache_info() is None and path.read_bytes() == before
    with Package.open(path, blocks=store.fetch) as fresh:
        store.enable(fresh)
        assert fresh.block_cache_info()['resident'] == ()


def test_lru_quota_clear_and_bypass(thin):
    path, store, _ = thin
    with Package.open(path, blocks=store.fetch) as p:
        store.enable(p)
        a, b, c = (p.resolve(k) for k in 'abc')
        for item in (a, b, a, c):
            item.read(0, 1)
            assert p.block_cache_info()['resident_bytes'] <= 8
        assert p.block_cache_info()['resident'] == (a.root, c.root)
        assert p.block_cache_info()['evictions'] == 1
        assert p.resolve('clone').read(0, 4) == b'bbbb'
        assert store.fetches == [a.root, b.root, c.root, b.root]
        assert p.evict_block(c.root) and not p.evict_block(c.root)
        store.bypass.add(b.root)
        for _ in range(2):
            assert b.read(0, 1) == b'b'
        assert not p.block_cache_info()['resident']
        assert p.block_cache_info()['bypasses'] == 2
        store.bypass.clear()
        b.read(0, 1)
        p.clear_block_cache()
        assert p.block_cache_info()['resident_bytes'] == 0
        b.read(0, 1)
        assert p.block_cache_info() == dict(max_bytes=8, resident_bytes=4, resident=(b.root,),
                                            hits=1, misses=6, bypasses=2, fetches=8,
                                            admissions=6, evictions=4, errors=0)


def test_page_and_stream_boundaries(thin):
    path, store, _ = thin
    with Package.open(path, blocks=store.fetch) as p:
        store.enable(p, 4096)
        pages = p.resolve('pages')
        assert pages.read(4094, 4) == b'pppp'
        assert len(store.fetches) == 1 and p.block_cache_info()['hits'] == 1
        assert pages.read(8190, 6) == b'pptail'
        assert p.block_cache_info()['resident_bytes'] == 4
        for _ in range(2):
            assert p.resolve('stream').read(CHUNK - 1, 5) == b'stail'
        assert p.block_cache_info()['bypasses'] == 2
        assert p.block_cache_info()['resident_bytes'] == 4
        assert len(store.fetches) == 4


def test_live_revocation_and_missing_origin(thin):
    path, store, _ = thin
    with Package.open(path, blocks=store.fetch) as p:
        store.enable(p)
        r = p.resolve('b')
        assert r.read(0, 4) == b'bbbb'
        store.denied.add(r.root)
        with pytest.raises(PermissionError):
            r.read(0, 1)
        assert not p.block_cache_info()['resident']
        store.denied.clear()
        r.read(0, 1)
        del store.data[r.root]
        with pytest.raises(PermissionError):
            r.read(0, 1)
        assert not p.block_cache_info()['resident']
        assert len(store.fetches) == 2 and len(store.checks) == 4
        assert p.block_cache_info()['errors'] == 2


def test_isolation_and_origin_replacement(thin):
    path, store, _ = thin
    other = Store()
    other.data.update(store.data)
    with Package.open(path, blocks=store.fetch) as p, Package.open(path, blocks=other.fetch) as q:
        store.enable(p)
        other.enable(q)
        key = p.resolve('b').root
        p.resolve('b').read(0, 1)
        other.denied.add(key)
        with pytest.raises(PermissionError):
            q.resolve('b').read(0, 1)
        other.denied.clear()
        q.resolve('b').read(0, 1)
        assert store.fetches == other.fetches == [key]
        p.blocks = other.fetch
        with pytest.raises(ValueError, match='changed block origin'):
            p.resolve('b').read(0, 1)
        assert not p.block_cache_info()['resident'] and q.block_cache_info()['resident'] == (key,)


@pytest.mark.parametrize('bad', [b'zzzz', b'b', bytearray(b'bbbb'), b'x' * (CHUNK + 1)],
                         ids=['wrong-content', 'short', 'mutable', 'oversized'])
def test_invalid_origin_never_admitted(thin, bad):
    path, store, _ = thin
    with Package.open(path, blocks=store.fetch) as p:
        store.enable(p)
        r = p.resolve('b')
        store.data[r.root] = bad
        with pytest.raises(ValueError):
            r.read(0, 1)
        assert p.block_cache_info()['admissions'] == 0
        store.data[r.root] = b'bbbb'
        assert r.read(0, 4) == b'bbbb'
        assert len(store.fetches) == 2


def test_cached_corruption_fails_closed(thin):
    path, store, _ = thin
    with Package.open(path, blocks=store.fetch) as p:
        store.enable(p)
        r = p.resolve('b')
        r.read(0, 1)
        p._thin_cache.entries[r.root] = b'zzzz'  # fault injection only
        with pytest.raises(ValueError, match='corrupt cached leaf'):
            r.read(0, 1)
        assert p.block_cache_info()['resident_bytes'] == 0
        assert r.read(0, 4) == b'bbbb'


def test_verify_and_standalone_require_origin(thin, tmp_path):
    path, store, _ = thin
    with Package.open(path, blocks=store.fetch) as p:
        store.enable(p)
        r = p.resolve('b')
        r.read(0, 4)
        p.verify(expected=p.head)
        assert store.fetches.count(r.root) == 2
        assert p.block_cache_info()['resident'] == (r.root,)
        store.data[r.root] = b'xxxx'
        with pytest.raises(ValueError, match='corrupt leaf'):
            p.verify(expected=p.head)
        assert not p.block_cache_info()['resident']
        store.data[r.root] = b'bbbb'
        r.read(0, 4)
        del store.data[r.root]
        with pytest.raises(PermissionError):
            p.standalone(tmp_path / 'copy')
        assert not (tmp_path / 'copy').exists()


def test_zero_disabled_and_invalid_policy(thin):
    path, store, _ = thin
    with Package.open(path) as no_origin, Package.open(path, writable=True, blocks=store.fetch) as writer:
        for pack in (no_origin, writer):
            with pytest.raises(ValueError):
                store.enable(pack)
    with Package.open(path, blocks=store.fetch) as p:
        for limit in (True, -1, 4.0):
            with pytest.raises(ValueError):
                store.enable(p, limit)
        with pytest.raises(ValueError):
            p.enable_block_cache(max_bytes=8, authorize=None, admit=store.admit)
        for _ in range(2):
            p.resolve('b').read(0, 1)
        assert p.block_cache_info() is None and not store.checks
        store.enable(p, 0)
        for _ in range(2):
            p.resolve('b').read(0, 1)
        assert len(store.fetches) == 4 and len(store.checks) == 2
        assert p.block_cache_info()['resident_bytes'] == 0
        with pytest.raises(ValueError):
            store.enable(p, 8)


def test_callback_errors_never_fall_back(thin):
    path, store, _ = thin
    fault = None

    def live(key):
        if fault == 'offline':
            raise ConnectionError('unavailable')
        if fault == 'ambiguous':
            return 1
        return store.live(key)

    def admit(key, size):
        if fault == 'policy':
            raise RuntimeError('unknown policy')
        return fault != 'fetch'

    def fetch(key):
        if fault == 'fetch':
            raise FileNotFoundError('no longer available')
        return store.fetch(key)

    with Package.open(path, blocks=fetch) as p:
        p.enable_block_cache(max_bytes=4, authorize=live, admit=admit)
        r = p.resolve('b')
        for mode, error in [('offline', ConnectionError), ('ambiguous', PermissionError),
                            ('policy', RuntimeError), ('fetch', FileNotFoundError)]:
            fault = None
            assert r.read(0, 1) == b'b'
            fault = mode
            with pytest.raises(error):
                r.read(0, 1)
            assert not p.block_cache_info()['resident']
        assert p.block_cache_info()['errors'] == 4


def test_local_data_stays_local(thin):
    path, store, _ = thin
    with Package.open(path, writable=True) as writer:
        with writer.workspace(expected=writer.head) as w:
            w.put('local', b'local')
    with Package.open(path, blocks=store.fetch) as p:
        store.enable(p)
        assert p.resolve('local').read(0, 5) == b'local'
        assert not store.checks and not store.fetches
        assert p.resolve('c').read(0, 1) == b'c'
        assert p.block_cache_info()['resident'] == (p.resolve('c').root,)


def test_multiple_victims_and_failed_admission(thin):
    path, store, _ = thin
    with Package.open(path, blocks=store.fetch) as p:
        store.enable(p, 4096)
        for name in 'abc':
            p.resolve(name).read(0, 1)
        before = p.block_cache_info()['resident']
        page = next(k for k, v in store.data.items() if v == b'p' * 4096)
        store.data[page] = b'x' * 4096
        with pytest.raises(ValueError, match='corrupt leaf'):
            p.resolve('pages').read(0, 1)
        assert p.block_cache_info()['resident'] == before
        store.data[page] = b'p' * 4096
        assert p.resolve('pages').read(0, 1) == b'p'
        assert p.block_cache_info()['resident'] == (page,)
        assert p.block_cache_info()['evictions'] == 3
        assert p.block_cache_info()['resident_bytes'] == 4096
