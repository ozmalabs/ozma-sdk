# SPDX-License-Identifier: MIT
import io
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from ozma_sdk import Package
from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.ozmapack import CHUNK


class GreetingVector(unittest.TestCase):
    def test_vector_and_snapshot(self):
        with TemporaryDirectory() as directory:
            _check_vector_and_snapshot(Path(directory))


def _check_vector_and_snapshot(tmp_path):
    path = tmp_path / 'test.ozma'
    with Package.create(path, package_id='vector') as pack:
        with pack.workspace(expected=pack.head) as w:
            assert (
                w.put('greeting', b'hello')
                == '2a965f5d13b1a8347a5101a69c85f5499a720da1f4464e8095dfe72185b6b8fb'
            )
        assert pack.head == 'c3173279e142b947dc03fa3ddf9c6bbd436a0d8681f8ddf7427e2601c7f88630'
        pack.snapshot(tmp_path / 'copy.ozma')
        with Package.open(tmp_path / 'copy.ozma') as other:
            assert other.verify(expected=pack.head)['blocks'] == 1
            assert other.resolve('greeting').read(1, 3) == b'ell'
            with pytest.raises(ValueError), other.workspace(expected=other.head):
                pass


def test_aperture_and_cow(tmp_path):
    with Package.create(tmp_path / 'p') as p:
        data = b'x' * (CHUNK * 65 + 4)
        with p.workspace(expected=p.head, evidence={'intent': 'example'}) as w:
            rev = w.put('asset', io.BytesIO(data), metadata={'path': 'a/data'})
            w.put('asset', data, rep='alternate')
            w.put('array', struct.pack('<4i', 1, 2, 3, 4), metadata={'dtype': '<i', 'shape': [2, 2]})
        assert p.resolve('array').element(1, 0) == 3
        before = p.head
        original = p.files()['a/data']
        count = p.verify()['blocks']
        with p.workspace(expected=before) as w:
            w.patch('asset', CHUNK * 64 - 1, b'ab', expected=rev)
        assert p.verify()['blocks'] - count <= 5
        assert original.read(CHUNK * 64 - 2, 4) == b'xxxx'
        assert p.resolve('asset').read(CHUNK * 64 - 2, 4) == b'xabx'
        assert p.resolve('asset', at=before).revision == rev
        with p.workspace(expected=p.head) as w:
            w.retire('asset')
        with pytest.raises(KeyError):
            p.resolve('asset')
        assert len(list(p.history('asset'))) == 3
        assert p.verify()['changes'] == 5


def test_stale_abort_and_damage(tmp_path):
    with Package.create(tmp_path / 'p') as p, Package.open(tmp_path / 'p', writable=True) as other:
        old = p.head
        with pytest.raises(ValueError), p.workspace(expected=old) as failed:
            failed.put('a', b'one')
            failed.put('bad', b'b', metadata={'path': '../escape'})
        assert old == p.head
        with p.workspace(expected=old) as w:
            with pytest.raises(ValueError):
                failed.put('escaped', b'')
            w.put('a', b'one')
        with pytest.raises(ValueError), other.workspace(expected=old):
            pass
        p.db.execute("UPDATE blocks SET data=x'414243'")
        with pytest.raises(ValueError):
            p.verify()
        with pytest.raises(ValueError):
            p.resolve('a').read(0, 1)


def test_crash(tmp_path):
    path = tmp_path / 'p'
    with Package.create(path) as p:
        head = p.head
    code = """import os,sys
from ozma_sdk import Package
with Package.open(sys.argv[1],writable=True) as p,p.workspace(expected=p.head) as w:
    w.put('bad',os.urandom(5*1024**2))
    os._exit(17)
"""
    assert (
        subprocess.run(
            [sys.executable, '-c', code, str(path)],
            env={**os.environ, 'PYTHONPATH': os.pathsep.join(sys.path)},
        ).returncode
        == 17
    )
    with Package.open(path, writable=True) as p:
        assert p.verify(expected=head)['changes'] == 0


def test_delta_roundtrip(tmp_path):
    ledger = Ledger(tmp_path / 'before')
    new = Ledger(tmp_path / 'after')
    a = ledger.append('scope', 'claim', {'message': 'hi'})
    ledger.append('scope', 'amend', {'n': 2}, parents=[a])
    with Package.create(tmp_path / 'p') as p:
        with p.workspace(expected=p.head) as w:
            assert w.ledger(ledger) == 2
        assert p.restore_ledger(new) == 2
    assert ledger.feed() == new.feed()


def test_persisted_aperture(tmp_path):
    body = b'{"id":"demo","nodes":[{"local_id":1,"type":"A"},{"local_id":2,"type":"B"}]}'
    with Package.create(tmp_path / 'p') as p:
        with p.workspace(expected=p.head) as w:
            w.ocelot('seed', body)
        point = p.head
        assert p.resolve('seed').page('nodes', 1)['items'][0]['item']['type'] == 'B'
        with p.workspace(expected=point) as w:
            w.patch('seed', body.index(b'"B"') + 1, b'C', expected=p.resolve('seed').revision)
        with pytest.raises(ValueError, match='stale'):
            p.resolve('seed').page('nodes')
        assert p.resolve('seed', at=point).page('nodes', at=point)['count'] == 2


def test_relation_revision(tmp_path):
    with Package.create(tmp_path / 'p') as p:
        with p.workspace(expected=p.head) as w:
            w.relate('rel', 'a', 'supports', 'b', status='inferred')
        point = p.head
        with p.workspace(expected=point) as w:
            w.relate('rel', 'a', 'supports', 'c', status='disputed')
        assert list(p.relationships('b', incoming=True)) == []
        assert next(p.relationships('b', incoming=True, at=point)).resource_id == 'rel'
        assert next(p.relationships('a')).metadata['status'] == 'disputed'
        assert p.verify()['changes'] == 2
