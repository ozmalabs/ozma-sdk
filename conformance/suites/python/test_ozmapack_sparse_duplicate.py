# SPDX-License-Identifier: MIT
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from test_ozmapack_layouts import MemoryPack


class SparseDuplicate(unittest.TestCase):
    limits = dict(max_nodes=32768, max_edges=262144)
    layouts = ('stream', 'grouped', 'paged')

    def test_caught_duplicate_before_storage(self):
        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'mixed'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        old = {k: w.put('x', b'abc', rep=k, layout=k) for k in self.layouts}
                    head = p.head
                    with p.workspace(expected=head) as w:
                        for k in self.layouts:
                            opts = dict(self.limits, expected=old[k], rep=k)
                            getattr(w, k+'_sparse_write')('x', 65536, b'y', **opts)
                            pending = w.pending.copy()
                            before = p.db.total_changes, path.stat().st_size
                            with patch.object(w, '_store', side_effect=AssertionError('block store')), \
                                 patch.object(w, '_revision', side_effect=AssertionError('revision store')):
                                for op, args in [('sparse_write', (4095, b'new')), ('punch', (0, 1)),
                                                 ('truncate', (2,))]:
                                    with self.assertRaisesRegex(ValueError, '^duplicate binding or full batch$'):
                                        getattr(w, k+'_'+op)('x', *args, **opts)
                            self.assertEqual(w.pending, pending)
                            self.assertEqual((p.db.total_changes, path.stat().st_size), before)
                    new = p.head
                with Package.open(path) as p:
                    self.assertNotEqual(new, head)
                    for k in self.layouts:
                        self.assertEqual(p.resolve('x', k, at=head).read(0, 4), b'abc')
                        self.assertEqual(p.resolve('x', k).read(65535, 3), b'\0y')
                    self.assertEqual(p.db.execute('SELECT count(*) FROM revisions').fetchone()[0], 6)
                    self.assertEqual(p.db.execute('SELECT count(*) FROM blocks').fetchone()[0],
                                     p.verify(expected=new)['blocks'])

    def test_escape_rolls_back(self):
        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'mixed'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        old = {k: w.put(k, b'abc', layout=k) for k in self.layouts}
                    head = p.head
                    for k in self.layouts:
                        with self.assertRaisesRegex(ValueError, 'duplicate binding or full batch'):
                            with p.workspace(expected=head) as w:
                                for name in self.layouts:
                                    getattr(w, name+'_truncate')(name, 65537, expected=old[name], **self.limits)
                                getattr(w, k+'_punch')(k, 0, 1, expected=old[k], **self.limits)
                        with Package.open(path) as reader:
                            self.assertEqual(reader.head, head)
                            self.assertEqual({name: reader.resolve(name).revision for name in self.layouts}, old)
                            reader.verify(expected=head)

    def test_error_order(self):
        for k in self.layouts:
            with self.subTest(layout=k), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', b'abc', layout=k)
                with p.workspace(expected=p.head) as w:
                    staged = w.put('x', b'first', layout=k)
                    opts = dict(self.limits, expected=rev)
                    cases = [('truncate', (True,), {}, 'invalid truncate'),
                             ('sparse_write', (0, b''), {}, 'invalid sparse write'),
                             ('punch', (0, 0), {}, 'invalid punch'),
                             ('truncate', (1,), dict(expected=staged), 'stale revision'),
                             ('punch', (-1, 1), {}, 'invalid offset'),
                             ('truncate', (1,), dict(max_edges=-1), 'invalid layout limit'),
                             ('sparse_write', ((1 << 63)-1, b'a'), {}, 'invalid sparse write end'),
                             ('truncate', (1,), dict(max_nodes=0), 'layout node limit'),
                             ('truncate', (3,), {}, 'unchanged binding'),
                             ('punch', (3, 1), {}, 'unchanged binding'),
                             ('sparse_write', (0, b'abc'), {}, 'duplicate binding or full batch')]
                    if k != 'stream':
                        cases.append(('truncate', (1,), dict(max_edges=0), 'layout edge limit'))
                    for op, args, override, reason in cases:
                        with self.assertRaisesRegex(ValueError, '^'+reason+'$'):
                            getattr(w, k+'_'+op)('x', *args, **(opts | override))
                    for wrong in set(self.layouts)-{k}:
                        with self.assertRaisesRegex(ValueError, 'tree does not match '+wrong+' layout'):
                            getattr(w, wrong+'_truncate')('x', 1, **opts)

    def test_batch_capacity(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                old = {k: w.put(k, b'abc', layout=k) for k in self.layouts}
            with p.workspace(expected=p.head) as w:
                for i in range(4095):
                    w.put('f'+str(i), b'x')
                w.stream_truncate('stream', 1, expected=old['stream'], **self.limits)
                self.assertEqual(len(w.pending), 4096)
                with patch.object(w, '_store', side_effect=AssertionError('block store')):
                    for k in ('grouped', 'paged'):
                        with self.assertRaisesRegex(ValueError, 'duplicate binding or full batch'):
                            getattr(w, k+'_truncate')(k, 2, expected=old[k], **self.limits)
            self.assertEqual(p.resolve('stream').size, 1)
            self.assertEqual(p.resolve('paged').size, 3)
