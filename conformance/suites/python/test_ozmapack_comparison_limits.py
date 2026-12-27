# SPDX-License-Identifier: MIT
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK, _block_record
from test_ozmapack_layouts import MemoryPack


class ComparisonLimits(unittest.TestCase):
    sparse = dict(max_nodes=128, max_edges=256)
    append = dict(layout='stream', max_edges=0, max_leaf_bytes=0)

    def test_grouped_wrapper_after_short_tail(self):
        # Both writers emit the same leaf, region and final unary wrapper.
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'ab', layout='grouped')
                w.put('target', b'abc', layout='grouped')
            head = p.head
            target = p.resolve('target')
            (region, _), = p._block(target.root, target.size, target.height)
            cost = 3 + len(p.block(region)) + len(p.block(target.root))
            for method, args, opts in [('bounded_append', (b'c',), dict(layout='grouped')),
                                       ('grouped_sparse_write', (2, b'c'), dict(max_nodes=3))]:
                with self.subTest(method=method):
                    for calls, size, reason in [(2, cost, 'count'), (3, cost-1, 'byte')]:
                        with self.assertRaisesRegex(ValueError, 'comparison '+reason+' limit'), p.workspace(expected=head) as w:
                            getattr(w, method)('x', *args, expected=rev, max_edges=8, max_leaf_bytes=2,
                                               max_comparisons=calls, max_comparison_bytes=size, **opts)
                    self.assertEqual(p.head, head)
            with p.workspace(expected=head) as w:
                w.grouped_sparse_write('x', 2, b'c', expected=rev, max_nodes=3, max_edges=8,
                                       max_leaf_bytes=2, max_comparisons=3, max_comparison_bytes=cost)
            self.assertEqual(p.resolve('x').root, target.root)

    def test_misses_and_legacy_append(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                old = {r: w.put(r, b'') for r in 'abc'}
            with p.workspace(expected=p.head) as w:
                w.bounded_append('a', b'new', expected=old['a'], max_comparisons=0,
                                 max_comparison_bytes=0, **self.append)
                w.bounded_append('b', b'new', expected=old['b'], max_comparisons=None,
                                 max_comparison_bytes=None, **self.append)
                with self.assertRaises(TypeError):
                    w.append('c', b'new', layout='stream', expected=old['c'], max_comparisons=0)
                w.append('c', b'new', layout='stream', expected=old['c'])
            self.assertEqual([p.resolve(r).read(0, 3) for r in 'abc'], [b'new']*3)

    def test_repeated_hits_and_per_edit_reset(self):
        leaf = b'x'*CHUNK
        key, size, _ = _block_record(leaf, None)
        branch = _block_record(None, [(key, size)]*3)[2]
        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'pack'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        old = {r: w.put(r, b'') for r in 'ab'}
                    head = p.head

                    def batch(first, second):
                        with p.workspace(expected=head) as w:
                            for r, caps in zip('ab', (first, second)):
                                w.bounded_append(r, leaf*3, expected=old[r], **self.append, **caps)

                    # First edit hits its own leaf twice. The second also hits
                    # the first leaf and the serialized branch from that edit.
                    a = dict(max_comparisons=2, max_comparison_bytes=2*CHUNK)
                    b = dict(max_comparisons=4, max_comparison_bytes=3*CHUNK+len(branch))
                    for field, reason in [('max_comparisons', 'count'), ('max_comparison_bytes', 'byte')]:
                        for i, cap in enumerate((a, b)):
                            limits = [a, b]
                            limits[i] = {field: cap[field]-1}
                            with self.assertRaisesRegex(ValueError, 'comparison '+reason+' limit'):
                                batch(*limits)
                            self.assertEqual(p.head, head)
                    batch(a, b)
                with Package.open(path) as p:
                    for r in 'ab':
                        self.assertEqual(p.resolve(r).read(0, 3*CHUNK), leaf*3)
                        self.assertEqual(p.resolve(r, at=head).size, 0)
                    p.verify(expected=p.head)

    def test_empty_hit_and_sparse_limits(self):
        for k in ('stream', 'paged', 'grouped'):
            with self.subTest(layout=k), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    w.put('empty', b'')
                    rev = w.put('x', b'x', layout=k)
                    w.put('zero', b'\0', layout=k)
                for op, args in [('truncate', (0,)), ('punch', (0, 1)), ('sparse_write', (0, b'\0'))]:
                    with self.assertRaisesRegex(ValueError, 'comparison count limit'), p.workspace(expected=p.head) as w:
                        getattr(w, k+'_'+op)('x', *args, expected=rev, max_comparisons=0, **self.sparse)
                with p.workspace(expected=p.head) as w:
                    getattr(w, k+'_truncate')('x', 0, expected=rev, max_comparisons=1,
                                              max_comparison_bytes=0, **self.sparse)
                self.assertEqual(p.resolve('x').size, 0)

    def test_refuse_before_output_fetch(self):
        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                with Package.create(Path(tmp)/'pack', alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        rev = w.put('x', bytes(CHUNK))
                        w.put('hit', b'existing')
                    queries = []
                    with self.assertRaisesRegex(ValueError, 'comparison byte limit'), p.workspace(expected=p.head) as w:
                        p.db.set_trace_callback(queries.append)
                        try:
                            with patch.object(p.volume, 'read', side_effect=AssertionError) if p.volume else nullcontext():
                                w.bounded_append('x', b'existing', expected=rev, max_comparison_bytes=7, **self.append)
                        finally:
                            p.db.set_trace_callback(None)
                    if not p.volume:
                        self.assertFalse(any('SELECT data FROM blocks' in q for q in queries))

    def test_invalid_limits_and_integrity(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'')
                w.put('hit', b'abc')
            for field in ('max_comparisons', 'max_comparison_bytes'):
                for value in (False, -1, 1.5, '1'):
                    with self.assertRaisesRegex(ValueError, 'invalid comparison limit'), p.workspace(expected=p.head) as w:
                        w.bounded_append('x', b'abc', expected=rev, **self.append, **{field: value})
                    with self.assertRaisesRegex(ValueError, 'invalid comparison limit'), p.workspace(expected=p.head) as w:
                        w.stream_truncate('x', 1, expected=rev, **self.sparse, **{field: value})
            for bad in (b'xyz', b'longer'):
                with self.assertRaisesRegex(ValueError, 'corrupt existing block'), p.workspace(expected=p.head) as w:
                    p.db.execute('UPDATE blocks SET data=? WHERE hash=?', (bad, p.resolve('hit').root))
                    w.bounded_append('x', b'abc', expected=rev, max_comparisons=1, max_comparison_bytes=3, **self.append)
