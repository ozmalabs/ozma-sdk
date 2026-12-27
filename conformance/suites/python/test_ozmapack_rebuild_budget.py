# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.ozmapack import CHUNK
from test_ozmapack_layouts import MemoryPack


class RebuildBudget(unittest.TestCase):
    layouts = ('stream', 'grouped', 'paged')

    def test_repeated_reads_and_exact_thresholds(self):
        # Two identical 4 MiB subtrees. Crossing their boundary reads each
        # copy of the 64-way branch, and both final regions for page layouts.
        for k, width, wrapper in [('stream', 0, 0), ('grouped', 4, 1), ('paged', 16, 0)]:
            with self.subTest(layout=k), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', b'')
                with p.workspace(expected=p.head) as w:
                    rev = getattr(w, k+'_truncate')('x', 128*CHUNK, expected=rev, max_nodes=1,
                                                   max_edges=0, max_rebuild_edges=0)
                head = p.head
                inspected = 2 + 64 + width + wrapper
                rebuilt = 2 + 2*64 + 2*width + wrapper
                opts = dict(expected=rev, max_nodes=3+int(bool(width))+wrapper, max_edges=inspected)
                for limit in (0, rebuilt-1, inspected):
                    with self.assertRaisesRegex(ValueError, 'rebuild edge limit'), p.workspace(expected=head) as w:
                        getattr(w, k+'_sparse_write')('x', 64*CHUNK-1, b'xy', max_rebuild_edges=limit, **opts)
                    self.assertEqual(p.head, head)
                with p.workspace(expected=head) as w:
                    getattr(w, k+'_sparse_write')('x', 64*CHUNK-1, b'xy', max_rebuild_edges=rebuilt, **opts)
                self.assertEqual(p.resolve('x').read(64*CHUNK-2, 4), b'\0xy\0')
                self.assertEqual(p.resolve('x', at=head).read(64*CHUNK-2, 4), bytes(4))
                p.verify(expected=p.head)

    def test_zero_unchanged_and_invalid(self):
        for k in self.layouts:
            with self.subTest(layout=k), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', b'')
                with p.workspace(expected=p.head) as w:
                    rev = getattr(w, k+'_sparse_write')('x', 2, b'z', expected=rev, max_nodes=1,
                                                       max_edges=0, max_rebuild_edges=0)
                head = p.head
                opts = dict(expected=rev, max_nodes=3, max_edges=2)
                for value in (True, -1, 1.0, '0'):
                    with self.assertRaisesRegex(ValueError, 'invalid rebuild limit'), p.workspace(expected=head) as w:
                        getattr(w, k+'_truncate')('x', 1, max_rebuild_edges=value, **opts)
                for op, args, cap in [('truncate', (3,), 0), ('punch', (3, 1), 0),
                                      ('sparse_write', (2, b'z'), 2)]:
                    with self.assertRaisesRegex(ValueError, 'unchanged binding'), p.workspace(expected=head) as w:
                        getattr(w, k+'_'+op)('x', *args, max_rebuild_edges=cap, **opts)
                # Grouped always unwraps the unary root, even on a full punch.
                with p.workspace(expected=head) as w:
                    getattr(w, k+'_punch')('x', 0, 3, max_rebuild_edges=int(k == 'grouped'), **opts)
                self.assertEqual(p.resolve('x').read(0, 3), bytes(3))
                self.assertEqual(p.resolve('x', at=head).read(0, 3), b'\0\0z')
