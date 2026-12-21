# SPDX-License-Identifier: MIT
import io
import errno
import os
import shutil
import struct
import subprocess
import pytest
from ozma_sdk import Package
from ozma_sdk.ozmafs import PinnedFile
from ozma_sdk.ozmapack_codec import Codec
from ozma_sdk import ozmapack_zfs as zfs


def test_physical_clone(tmp_path):
    source = tmp_path / 'original'
    data = os.urandom(4194304)
    source.write_bytes(data)
    with Package.create(tmp_path / 'volume', alignment=131072) as p, source.open('rb') as f:
        before = p.head
        try:
            with p.workspace(expected=before) as w:
                rev = w.put('a', f, reflink=True)
        except OSError as exc:
            if exc.errno not in (errno.ENOTTY, errno.EOPNOTSUPP, errno.EINVAL, errno.EXDEV):
                raise
            assert p.verify(expected=before)['changes'] == 0
            pytest.skip('filesystem does not support range cloning')
        p.resolve('a').reflink(tmp_path / 'out')
        p.snapshot(tmp_path / 'clone', reflink=True)
        source.unlink()
        with p.workspace(expected=p.head) as w:
            w.patch('a', 0, bytes([data[0] ^ 1]), expected=rev)
        with Package.open(tmp_path / 'clone') as clone:
            assert clone.resolve('a').open().read() == data == (tmp_path / 'out').read_bytes()


@pytest.mark.parametrize('alignment', [None, 4096, 65536])
def test_reflink(tmp_path, alignment):
    path = tmp_path / 'a'
    with Package.create(path, alignment=alignment) as p:
        data = os.urandom(180000)
        with p.workspace(expected=p.head) as w:
            w.put('a', data)
        r = p.resolve('a')
        blocks = p.verify()['blocks']
        with p.workspace(expected=p.head) as w:
            rev = w.clone('b', r)
        assert p.verify()['blocks'] == blocks
        if alignment:
            extents = list(r.extents())
            assert extents == list(p.resolve('b').extents())
            assert all(x[1] % alignment == 0 for x in extents)
        with p.workspace(expected=p.head) as w:
            w.patch('b', 80000, b'xyz', expected=rev)
        assert p.verify()['blocks'] == blocks + 2
        assert r.read(0, len(data)) == data
        if alignment:
            assert list(p.resolve('b').extents())[0] == extents[0]
        p.snapshot(tmp_path / 'copy', alignment=4096)
        with Package.open(tmp_path / 'copy') as copy:
            assert copy.verify(expected=p.head)


def test_thin(tmp_path):
    pool = {}
    with Package.create(tmp_path / 'p') as p:
        with p.workspace(expected=p.head) as w:
            w.put('data', b'a' * 65536 + b'b' * 65536)
        p.thin(tmp_path / 'q', publish=pool.__setitem__)
        head = p.head
    calls = []
    with Package.open(tmp_path / 'q', blocks=lambda k: calls.append(k) or pool[k]) as q:
        assert q.resolve('data').read(7, 4) == b'aaaa' and len(calls) == 1
        assert q.verify(expected=head)
        q.standalone(tmp_path / 'standalone')
        q.resolve('data').restore(tmp_path / 'independent')
        pool[calls[0]] = b'x' * 65536
        with pytest.raises(ValueError):
            q.resolve('data').read(0, 1)
    pool.clear()
    with Package.open(tmp_path / 'standalone') as local:
        assert local.verify(expected=head)
        assert (
            local.resolve('data').open().read()
            == (tmp_path / 'independent').read_bytes()
            == b'a' * 65536 + b'b' * 65536
        )


def test_restore_independent(tmp_path, monkeypatch):
    from ozma_sdk import ozmapack_disk

    def refuse(*args):
        raise AssertionError('unexpected reflink')

    monkeypatch.setattr(ozmapack_disk, 'clone_range', refuse)
    with Package.create(tmp_path / 'vol', alignment=4096) as p:
        with p.workspace(expected=p.head) as w:
            w.put('original', b'bytes')
        with p.workspace(expected=p.head) as w:
            w.clone('other', p.resolve('original'))
        for key in ['original', 'other']:
            p.resolve(key).restore(tmp_path / key, mode='independent')
        with pytest.raises(FileExistsError):
            p.resolve('original').restore(tmp_path / 'other')
    (tmp_path / 'vol').unlink()
    (tmp_path / 'original').write_bytes(b'changed')
    assert (tmp_path / 'other').read_bytes() == b'bytes'


def test_volume_recovery(tmp_path):
    path = tmp_path / 'vol'
    with Package.create(path, alignment=4096) as p, Package.open(path, writable=True) as stale:
        before = p.head
        with p.workspace(expected=before) as w:
            w.put('a', b'data')
        with pytest.raises(ValueError), stale.workspace(expected=before):
            pass
    with path.open('r+b') as f:
        f.seek(65536)
        f.write(b'torn')
    with Package.open(path) as restored:
        assert restored.verify(expected=before)


def test_nested_links(tmp_path):
    with Package.create(tmp_path / 'child') as c, Package.create(tmp_path / 'root', alignment=4096) as p:
        with c.workspace(expected=c.head) as w:
            w.put('a', b'abc')
        with p.workspace(expected=p.head) as w:
            w.link('link', c, 'a', path='view/a')
            w.nest('nested', c)
        with c.workspace(expected=c.head) as w:
            w.put('a', b'new')
        assert p.files(resolver=lambda *_: c)['view/a'].read(0, 3) == b'abc'
        with pytest.raises(ValueError):
            p.follow('link', lambda *_: p)
        with pytest.raises(ValueError):
            p.follow('link', lambda *_: c, depth=0)
    path = tmp_path / 'root'
    calls = []
    with path.open('rb') as stream:
        remote = PinnedFile(
            'pin', path.stat().st_size, lambda a, n: calls.append(n) or os.pread(stream.fileno(), n, a)
        )
        with Package.open(remote) as p, p.resolve('nested').nested() as child:
            assert child.resolve('a').read(0, 3) == b'abc' and max(calls) <= 262144


def test_codecs(tmp_path):
    pytest.importorskip('cryptography')
    keys = {'secret': os.urandom(32)}.__getitem__
    with Package.create(tmp_path / 'p', keys=keys) as p:
        with p.workspace(expected=p.head) as w:
            w.put(
                'hybrid', b'a' * 65536 + b'b' * 65536, codec=lambda i: Codec(i == 0, 'secret' if i else None)
            )
        assert p.resolve('hybrid').pinned().read(65535, 2) == b'ab'
        p.seal(tmp_path / 'sealed', codec=Codec(True, 'secret'), keys=keys)
        head = p.head
    with pytest.raises(ValueError):
        Package.open(tmp_path / 'sealed', keys=lambda _: bytes(32))
    with Package.open(tmp_path / 'sealed', keys=keys, require_key='secret') as sealed:
        assert sealed.verify(expected=head) and sealed.resolve('hybrid').pinned().read(65535, 2) == b'ab'


def send(base, order):
    header = struct.pack(order + 'IIQQQIIQQ256s', 0, 0, 0x2F5BACBAC, 1, 123, 2, 4, 20, base, b'pool/home@b')
    sums = [0] * 4
    for word in struct.unpack(order + '78I', header):
        sums[0] += word
        for n in range(1, 4):
            sums[n] += sums[n - 1]
    return header + struct.pack(order + 'II5Q264x', 5, 0, *sums, 20)


@pytest.mark.parametrize('base,order', [(0, '<'), (10, '>'), (10, '<')])
def test_send(tmp_path, base, order):
    raw = send(base, order)
    with Package.create(tmp_path / 'a') as p:
        before = p.head
        for bad in (raw[:-1], raw + raw, raw[:320] + bytes(32) + raw[352:]):
            with pytest.raises(ValueError):
                zfs.ingest(p, io.BytesIO(bad), expected=before)
        result = zfs.ingest(p, io.BytesIO(raw), expected=before, codec=Codec(True) if base else None)
        assert result['mode'] == ('incremental' if base else 'full')
        assert zfs.record(p, result['key'], 1)['kind'] == 'END'
        sink = io.BytesIO()
        zfs.export(p, result['key'], sink)
        assert sink.getvalue() == raw
        if order == '<' and shutil.which('zstream'):
            subprocess.run(['zstream', 'dump'], input=sink.getvalue(), check=True, capture_output=True)
