# SPDX-License-Identifier: MIT
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK, _block_record
from test_ozmapack_layouts import MemoryPack


class NewStoreLimits(unittest.TestCase):
    append = dict(layout='stream', max_edges=0, max_leaf_bytes=0)
    sparse = dict(max_nodes=32, max_edges=64)

    def test_invalid_and_legacy(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'')
            for field in ('max_new_blocks', 'max_new_bytes'):
                for value in (True, False, -1, 1.0, '1'):
                    with self.assertRaisesRegex(ValueError, 'invalid new block limit'), p.workspace(expected=p.head) as w:
                        w.bounded_append('x', b'a', expected=rev, **self.append, **{field: value})
                    with self.assertRaisesRegex(ValueError, 'invalid new block limit'), p.workspace(expected=p.head) as w:
                        w.paged_truncate('x', 1, expected=rev, **self.sparse, **{field: value})
            with p.workspace(expected=p.head) as w:
                with self.assertRaises(TypeError):
                    w.append('x', b'a', expected=rev, layout='stream', max_new_bytes=0)
                with self.assertRaises(TypeError):
                    w.truncate('x', 1, expected=rev, layout='paged', max_new_blocks=0)
                w.bounded_append('x', b'a', expected=rev, max_new_blocks=None, max_new_bytes=None, **self.append)

    def test_empty_miss_then_hit(self):
        for layout in ('stream', 'grouped', 'paged'):
            with self.subTest(layout=layout), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = {k: w.put(k, b'x', layout=layout) for k in 'ab'}
                with self.assertRaisesRegex(ValueError, 'new block count limit'), p.workspace(expected=p.head) as w:
                    getattr(w, layout+'_truncate')('a', 0, expected=rev['a'], max_new_blocks=0, **self.sparse)
                with p.workspace(expected=p.head) as w:
                    truncate = getattr(w, layout+'_truncate')
                    truncate('a', 0, expected=rev['a'], max_new_blocks=1, max_new_bytes=0,
                             max_comparisons=0, **self.sparse)
                    truncate('b', 0, expected=rev['b'], max_new_blocks=0, max_new_bytes=0,
                             max_comparisons=1, max_comparison_bytes=0, **self.sparse)
                self.assertEqual([p.resolve(k).size for k in 'ab'], [0, 0])

    def test_aligned_reversion_grows_file_on_publication_without_new_blocks(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'p'
            with Package.create(path, alignment=4096) as p:
                with p.workspace(expected=p.head) as w:
                    original = w.put('x', b'A')
                with p.workspace(expected=p.head) as w:
                    changed = w.put('x', b'B')
                head, size = p.head, path.stat().st_size
                with p.workspace(expected=head) as w:
                    restored = w.stream_sparse_write('x', 0, b'A', expected=changed,
                                                     max_new_blocks=0, max_new_bytes=0, **self.sparse)
                    self.assertEqual(restored, original)
                    self.assertEqual(path.stat().st_size, size)
                self.assertGreater(path.stat().st_size, size)
            with Package.open(path) as p:
                self.assertNotEqual(p.head, head)
                self.assertEqual(p.resolve('x').revision, original)
                self.assertEqual(p.resolve('x', at=head).read(0, 1), b'B')

    def test_repeated_leaf_and_late_branch_rollback(self):
        leaf = b'X'*CHUNK
        key, n, _ = _block_record(leaf, None)
        raw = CHUNK + len(_block_record(None, [(key, n)]*3)[2])
        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'p'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        old = {k: w.put(k, b'') for k in 'ab'}
                    head = p.head

                def batch(**limits):
                    with Package.open(path, writable=True) as p, p.workspace(expected=head) as w:
                        w.bounded_append('a', b'!', expected=old['a'], max_new_blocks=1, max_new_bytes=1,
                                         **self.append)
                        w.bounded_append('b', leaf*3, expected=old['b'], max_comparisons=2,
                                         max_comparison_bytes=2*CHUNK, **limits, **self.append)

                for field, cap, reason in [('max_new_blocks', 1, 'count'), ('max_new_bytes', raw-1, 'byte')]:
                    with self.assertRaisesRegex(ValueError, 'new block '+reason+' limit'):
                        batch(**{field: cap})
                    with Package.open(path) as p:
                        self.assertEqual(p.head, head)
                        self.assertEqual({k: p.resolve(k).revision for k in 'ab'}, old)
                        p.verify(expected=head)
                batch(max_new_blocks=2, max_new_bytes=raw)
                with Package.open(path) as p:
                    self.assertEqual(p.resolve('a').read(0, 1), b'!')
                    self.assertEqual(p.resolve('b').read(0, 3*CHUNK), leaf*3)
                    p.verify(expected=p.head)

    def test_late_sparse_refusal_rolls_back_batch(self):
        def catalog(p):
            return {table: set(p.db.execute('SELECT * FROM '+table))
                    for table in ('blocks', 'revisions', 'generations', 'changes')}

        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'p'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        old = {k: w.put(k, b'ab', layout='paged') for k in 'ax'}
                    head, before = p.head, catalog(p)
                    with self.assertRaisesRegex(ValueError, '^new block count limit$'):
                        with p.workspace(expected=head) as w:
                            w.put('a', b'staged')
                            staged = catalog(p)['blocks']
                            # The new leaf fits; its page group exceeds the allowance.
                            try:
                                w.paged_sparse_write('x', 2, b'c', expected=old['x'], max_new_blocks=1, **self.sparse)
                            except ValueError:
                                self.assertEqual(set(w.pending), {('a', 'native')})
                                added = catalog(p)['blocks'] - staged
                                self.assertEqual({key for key, _ in added}, {_block_record(b'abc', None)[0]})
                                raise
                with Package.open(path) as p:
                    self.assertEqual(p.head, head)
                    self.assertEqual({k: p.resolve(k).revision for k in old}, old)
                    self.assertEqual(catalog(p), before)
                    p.verify(expected=head)

    def test_grouped_wrapper_is_a_new_record(self):
        leaf, n, _ = _block_record(b'abc', None)
        region, _, raw = _block_record(None, [(leaf, n)])
        cost = n + len(raw) + len(_block_record(None, [(region, n)])[2])
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'ab', layout='grouped')
            head = p.head

            def write(count, size):
                with p.workspace(expected=head) as w:
                    w.grouped_sparse_write('x', 2, b'c', expected=rev, max_leaf_bytes=2, max_comparisons=0,
                                           max_new_blocks=count, max_new_bytes=size, **self.sparse)

            with self.assertRaisesRegex(ValueError, 'new block count limit'):
                write(2, cost)
            with self.assertRaisesRegex(ValueError, 'new block byte limit'):
                write(3, cost-1)
            write(3, cost)
            self.assertEqual(p.resolve('x').read(0, 3), b'abc')

    def test_refuse_before_storage(self):
        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                with Package.create(Path(tmp)/'p', alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        rev = w.put('x', b'ab')
                    for field, cap, reason in [('max_new_blocks', 0, 'count'), ('max_new_bytes', 1, 'byte')]:
                        sql = []
                        with self.assertRaisesRegex(ValueError, 'new block '+reason+' limit'), p.workspace(expected=p.head) as w:
                            p.db.set_trace_callback(sql.append)
                            try:
                                with patch.object(p.volume, 'write', side_effect=AssertionError) if p.volume else nullcontext():
                                    w.stream_punch('x', 0, 1, expected=rev, **self.sparse, **{field: cap})
                            finally:
                                p.db.set_trace_callback(None)
                        self.assertFalse(any(q.startswith('INSERT INTO blocks') for q in sql))

    def test_new_limits_keep_hit_validation(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'')
                w.put('hit', b'abc')
            with self.assertRaisesRegex(ValueError, 'corrupt existing block'), p.workspace(expected=p.head) as w:
                p.db.execute('UPDATE blocks SET data=? WHERE hash=?', (b'xyz', p.resolve('hit').root))
                w.stream_sparse_write('x', 0, b'abc', expected=rev, max_new_blocks=0, max_new_bytes=0, **self.sparse)
