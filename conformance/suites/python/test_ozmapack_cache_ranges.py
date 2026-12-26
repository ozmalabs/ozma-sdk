# SPDX-License-Identifier: MIT
import sqlite3
from contextlib import closing

import pytest

from ozma_sdk import Package


@pytest.fixture
def thin(tmp_path):
    pool = {}
    path = tmp_path / 'thin'
    with Package.create(tmp_path / 'src') as src:
        with src.workspace(expected=src.head) as w:
            w.put('pages', b'a' * 4096 + b'b' * 4096 + b'end', layout='paged')
            w.put('stream', b's' * 65536 + b't' * 65536)
            w.put('shared', b'a' * 8192, layout='paged')
            w.put('tiny', b'end')
        src.thin(path, publish=pool.__setitem__)
    return path, pool


def test_leaf_slices_and_eof(thin):
    path, pool = thin
    events = []

    def ranges(key, size, offset, length):
        events.append((pool[key][:1], size, offset, length))
        return length < size

    with Package.open(path, blocks=pool.__getitem__) as p:
        p.enable_block_cache(max_bytes=131072, authorize=pool.__contains__,
                             admit=lambda k, n: True, admit_range=ranges)
        pages = p.resolve('pages')
        assert pages.read(4094, 4100) == b'aa' + b'b' * 4096 + b'en'
        assert events == [(b'a', 4096, 4094, 2), (b'b', 4096, 0, 4096), (b'e', 3, 0, 2)]
        assert p.block_cache_info()['bypasses'] == 1
        events.clear()
        assert pages.read(8192, 100) == b'end'
        assert pages.read(8195, 1) == pages.read(0, 0) == b''
        assert events == [(b'e', 3, 0, 3)]
        assert p.block_cache_info()['evictions'] == 1
        assert p.block_cache_info()['resident_bytes'] == 4096
        assert p.block_cache_traffic() == dict(provider_bytes=8198, cached_leaf_bytes=0)
        events.clear()
        assert p.resolve('stream').read(65535, 4) == b'sttt'
        assert events == [(b's', 65536, 65535, 1), (b't', 65536, 0, 3)]


def test_same_leaf_two_offsets_and_warm_bypass(thin):
    path, pool = thin
    events = []

    def ranges(key, size, offset, length):
        events.append((key, size, offset, length))
        return offset != 1

    with Package.open(path, blocks=pool.__getitem__) as p:
        p.enable_block_cache(max_bytes=4096, authorize=pool.__contains__,
                             admit=lambda k, n: True, admit_range=ranges)
        r = p.resolve('shared')
        assert r.read(4095, 2) == b'aa'
        key = events[0][0]
        assert events == [(key, 4096, 4095, 1), (key, 4096, 0, 1)]
        assert p.block_cache_info()['hits'] == 1
        assert r.read(4097, 1) == b'a'
        assert events[-1] == (key, 4096, 1, 1)
        assert not p.block_cache_info()['resident']
        assert p.block_cache_traffic() == dict(provider_bytes=8192, cached_leaf_bytes=4096)


def test_revoked_second_leaf_and_no_escalation(thin):
    path, pool = thin
    events = []
    denied = set()
    bypass = set()

    def note(stage, key):
        events.append((stage, pool[key][:1]))

    def live(key):
        note('live', key)
        return key not in denied and key in pool

    def admit(key, size):
        note('admit', key)
        return key not in bypass

    def ranges(key, size, offset, length):
        note('range', key)
        return True

    def fetch(key):
        note('fetch', key)
        if key in denied:
            pytest.fail('denied fetch')
        return pool[key]

    with Package.open(path, blocks=fetch) as p:
        p.enable_block_cache(max_bytes=8192, authorize=live, admit=admit, admit_range=ranges)
        r = p.resolve('pages')
        assert r.read(4095, 2) == b'ab'
        a, b = p.block_cache_info()['resident']
        denied.add(b)
        events.clear()
        with pytest.raises(PermissionError):
            r.read(4095, 2)
        assert events == [('live', b'a'), ('admit', b'a'), ('range', b'a'), ('live', b'b')]
        assert p.block_cache_info()['resident'] == (a,)
        assert p.block_cache_traffic() == dict(provider_bytes=8192, cached_leaf_bytes=4096)
        events.clear()
        bypass.add(a)
        assert r.read(0, 1) == b'a'
        assert events == [('live', b'a'), ('admit', b'a'), ('fetch', b'a')]
        assert not p.block_cache_info()['resident']
        denied.clear()
        assert r.read(4096, 1) == b'b'
        assert p.block_cache_info()['misses'] == 3


@pytest.mark.parametrize('answer', [None, 1, 'yes', False])
def test_non_true_is_bypass(thin, answer):
    path, pool = thin
    with Package.open(path, blocks=pool.__getitem__) as p:
        p.enable_block_cache(max_bytes=8, authorize=pool.__contains__, admit=lambda k, n: True,
                             admit_range=lambda *args: answer)
        assert p.resolve('tiny').read(0, 1) == b'e'
        assert p.block_cache_info()['bypasses'] == 1
        assert not p.block_cache_info()['resident']


def test_callback_failure_and_required_policy(thin):
    path, pool = thin
    fail = False

    def ranges(*args):
        if fail:
            raise RuntimeError('policy unavailable')
        return True

    with Package.open(path, blocks=pool.__getitem__) as p:
        opts = dict(max_bytes=8, authorize=pool.__contains__)
        with pytest.raises(TypeError):
            p.enable_block_cache(**opts, admit_range=ranges)
        with pytest.raises(ValueError):
            p.enable_block_cache(**opts, admit=None, admit_range=ranges)
        with pytest.raises(ValueError):
            p.enable_block_cache(**opts, admit=lambda k, n: True, admit_range=False)
        p.enable_block_cache(**opts, admit=lambda k, n: True, admit_range=ranges)
        tiny = p.resolve('tiny')
        tiny.read(1, 1)
        fail = True
        with pytest.raises(RuntimeError, match='policy unavailable'):
            tiny.read(1, 1)
        assert not p.block_cache_info()['resident']
        assert p.block_cache_info()['errors'] == 1
        assert p.block_cache_traffic() == dict(provider_bytes=3, cached_leaf_bytes=0)


def test_noneligible_paths_skip_hook(thin, tmp_path):
    path, pool = thin
    opts = dict(max_bytes=2, authorize=pool.__contains__, admit=lambda k, n: True,
                admit_range=lambda *args: pytest.fail('unexpected range hook'))
    with Package.open(path, blocks=pool.__getitem__) as p:
        p.enable_block_cache(**opts)
        assert p.resolve('tiny').read(1, 1) == b'n'
        assert p.block_cache_info()['bypasses'] == 1
    opts['max_bytes'] = 131072
    with Package.open(path, blocks=pool.__getitem__) as p:
        p.enable_block_cache(**opts)
        p.verify(expected=p.head)
        p.standalone(tmp_path / 'local')
    with Package.open(tmp_path / 'local', blocks=pool.__getitem__) as q:
        q.enable_block_cache(**opts)
        assert q.resolve('tiny').read(1, 1) == b'n'
        assert q.block_cache_info()['fetches'] == 0


def test_explicit_none_matches_omission(thin):
    path, pool = thin
    snapshots = []
    for opts in ({}, {'admit_range': None}):
        with Package.open(path, blocks=pool.__getitem__) as p:
            p.enable_block_cache(max_bytes=4096, authorize=pool.__contains__,
                                 admit=lambda k, n: True, **opts)
            r = p.resolve('pages')
            assert r.read(0, 4096) == b'a' * 4096
            assert r.read(1, 1) == b'a'
            snapshots.append((p.block_cache_info(), p.block_cache_traffic()))
    assert snapshots[0] == snapshots[1]
    assert snapshots[0][0]['hits'] == 1


def test_external_branch_not_a_leaf_slice(thin):
    path, pool = thin
    with Package.open(path) as p:
        root = p.resolve('pages').root
        pool[root] = p.block(root)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('DELETE FROM blocks WHERE hash=?', (root,))
    seen = []

    def ranges(key, size, offset, length):
        seen.append((key, size, offset, length))
        return True

    with Package.open(path, blocks=pool.__getitem__) as p:
        p.enable_block_cache(max_bytes=8192, authorize=pool.__contains__,
                             admit=lambda k, n: True, admit_range=ranges)
        assert p.resolve('pages').read(8193, 1) == b'n'
        assert seen == [(p.resolve('tiny').root, 3, 1, 1)]
        assert p.block_cache_info()['bypasses'] == 1
