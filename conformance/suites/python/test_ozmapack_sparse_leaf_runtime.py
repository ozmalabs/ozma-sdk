# SPDX-License-Identifier: MIT
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK, GROUP_LEAF, PAGE
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_sparse_estimate import estimate_sparse_rebuild
from test_ozmapack_layouts import MemoryPack


class SparseLeafRuntime(unittest.TestCase):
    layouts = (('stream', CHUNK), ('grouped', GROUP_LEAF), ('paged', PAGE))
    limits = dict(max_nodes=32768, max_edges=262144)

    def test_before_each_leaf_and_exact_retry(self):
        for k, unit in self.layouts:
            for op, args, params in [
                ('sparse_write', (unit-1, b'xy'), dict(offset=unit-1, length=2)),
                ('truncate', (unit+1,), dict(size=unit+1)),
                ('punch', (unit-1, 2), dict(offset=unit-1, length=2)),
            ]:
                with self.subTest(layout=k, op=op), MemoryPack() as p:
                    with p.workspace(expected=p.head) as w:
                        rev = w.put('x', b'A'*(2*unit), layout=k)
                    head = p.head
                    plan = estimate_sparse_rebuild(p, p.id, Pin(head, 'x', 'native', rev), layout=k,
                                                   operation=op, **params, **self.limits)
                    opts = dict(expected=rev, max_nodes=plan.source.nodes, max_edges=plan.source.edges,
                                max_rebuild_edges=plan.rebuild_edges)
                    for cap in (0, plan.writer_leaf_bytes-1, plan.writer_leaf_bytes):
                        with patch.object(p, '_block', wraps=p._block) as read:
                            def attempt():
                                with p.workspace(expected=head) as w:
                                    getattr(w, k+'_'+op)('x', *args, max_leaf_bytes=cap, **opts)
                            if cap < plan.writer_leaf_bytes:
                                with self.assertRaisesRegex(ValueError, 'sparse leaf byte limit'):
                                    attempt()
                                self.assertEqual(p.head, head)
                            else:
                                attempt()
                        sizes = [c.args[1] for c in read.call_args_list if not c.args[2]]
                        self.assertEqual(sizes, [unit]*(cap//unit))
                    self.assertNotEqual(p.head, head)
                    self.assertEqual(p.resolve('x', at=head).read(unit-1, 2), b'AA')

    def test_zero_and_independent_limits(self):
        for k, unit in self.layouts:
            with self.subTest(layout=k), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', b'', layout=k)
                with p.workspace(expected=p.head) as w:
                    rev = getattr(w, k+'_truncate')('x', unit, expected=rev, max_leaf_bytes=0, **self.limits)
                for invalid in (False, -1, 1.0, '1'):
                    with self.assertRaisesRegex(ValueError, 'invalid sparse leaf limit'), p.workspace(expected=p.head) as w:
                        getattr(w, k+'_truncate')('x', 0, expected=rev, max_leaf_bytes=invalid, **self.limits)
                # Whole overwrite reads the old leaf. Whole punch does not.
                with self.assertRaisesRegex(ValueError, 'sparse leaf byte limit'), p.workspace(expected=p.head) as w:
                    getattr(w, k+'_sparse_write')('x', 0, b'B'*unit, expected=rev, max_leaf_bytes=0, **self.limits)
                with p.workspace(expected=p.head) as w:
                    rev = getattr(w, k+'_sparse_write')('x', 0, b'B'*unit, expected=rev,
                                                       max_leaf_bytes=unit, **self.limits)
                with p.workspace(expected=p.head) as w:
                    getattr(w, k+'_punch')('x', 0, unit, expected=rev, max_leaf_bytes=0, **self.limits)
                self.assertEqual(p.resolve('x').read(0, 1), b'\0')

    def test_extreme_repeated_digest(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'')
            with p.workspace(expected=p.head) as w:
                rev = w.paged_truncate('x', (1 << 63)-1, expected=rev, max_leaf_bytes=0, **self.limits)
            buf = b'X'*(8 << 20)
            start = (4 << 20)-1
            cap = len(buf)+PAGE
            with patch.object(p, '_block', wraps=p._block) as read:
                with self.assertRaisesRegex(ValueError, 'sparse leaf byte limit'), p.workspace(expected=p.head) as w:
                    w.paged_sparse_write('x', start, buf, expected=rev, max_leaf_bytes=cap-1, **self.limits)
            keys = [c.args[0] for c in read.call_args_list if not c.args[2]]
            self.assertEqual((len(keys), len(set(keys))), (2048, 1))
            with p.workspace(expected=p.head) as w:
                w.paged_sparse_write('x', start, buf, expected=rev, max_leaf_bytes=cap, **self.limits)
            self.assertEqual(p.resolve('x').read(start-1, 3), b'\0XX')

    def test_mixed_rollback_reopen(self):
        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'mixed'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        old = {k: w.put('x', bytes(2*unit), layout=k, rep=k) for k, unit in self.layouts}
                    head = p.head

                def batch(cap):
                    with Package.open(path, writable=True) as p, p.workspace(expected=head) as w:
                        w.stream_truncate('x', 1, rep='stream', expected=old['stream'],
                                          max_leaf_bytes=CHUNK, **self.limits)
                        w.bounded_append('x', b'!', rep='grouped', layout='grouped', expected=old['grouped'],
                                         max_edges=16, max_leaf_bytes=0)
                        w.paged_sparse_write('x', PAGE-1, b'xy', rep='paged', expected=old['paged'],
                                             max_leaf_bytes=cap, **self.limits)

                with self.assertRaisesRegex(ValueError, 'sparse leaf byte limit'):
                    batch(2*PAGE-1)
                with Package.open(path) as p:
                    self.assertEqual(p.head, head)
                    self.assertEqual({k: p.resolve('x', k).revision for k in old}, old)
                    p.verify(expected=head)
                batch(2*PAGE)
                with Package.open(path) as p:
                    self.assertEqual(p.resolve('x', 'stream').size, 1)
                    self.assertEqual(p.resolve('x', 'grouped').read(2*GROUP_LEAF, 1), b'!')
                    self.assertEqual(p.resolve('x', 'paged').read(PAGE-1, 2), b'xy')
                    self.assertEqual(p.resolve('x', 'paged', at=head).read(PAGE-1, 2), bytes(2))
                    p.verify(expected=p.head)

    def test_legacy_paged(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'abc', layout='paged')
            for op, args in [('sparse_write', (0, b'X')), ('punch', (1, 1)), ('truncate', (2,))]:
                with p.workspace(expected=p.head) as w:
                    with self.assertRaises(TypeError):
                        getattr(w, op)('x', *args, layout='paged', expected=rev, max_leaf_bytes=0)
                    rev = getattr(w, op)('x', *args, layout='paged', expected=rev)
            self.assertEqual(p.resolve('x').read(0, 3), b'X\0')
