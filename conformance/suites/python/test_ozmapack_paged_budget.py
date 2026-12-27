# SPDX-License-Identifier: MIT
import unittest
from unittest.mock import patch

from ozma_sdk.ozmapack import CHUNK, PAGE
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import check_layout_large
from test_ozmapack_layouts import MemoryPack


class PagedBudget(unittest.TestCase):
    limits = dict(max_nodes=32768, max_edges=262144)

    def shape(self, p, rev):
        return check_layout_large(p, p.id, Pin(p.head, 'x', 'alt', rev), **self.limits)

    def test_dense_legacy_and_history(self):
        with MemoryPack() as p, MemoryPack() as legacy, MemoryPack() as dense:
            opts = dict(layout='paged', rep='alt', metadata={'n': 1})
            for package in (p, legacy, dense):
                with package.workspace(expected=package.head) as w:
                    rev = w.put('x', b'', **opts)
            history = [(p.head, rev, b'')]
            data = bytearray()
            for op, args in [('truncate', (1,)), ('truncate', (PAGE,)), ('sparse_write', (PAGE-1, b'abc')),
                             ('truncate', (CHUNK,)), ('sparse_write', (CHUNK-2, b'cross')),
                             ('punch', (PAGE, CHUNK-1)), ('truncate', (PAGE-1,)),
                             ('truncate', (CHUNK+3,)), ('sparse_write', (0, b'first')),
                             ('punch', (2, 2*CHUNK)), ('truncate', (0,))]:
                s = self.shape(p, rev)
                args0 = dict(expected=rev, rep='alt')
                with p.workspace(expected=p.head) as w:
                    rev = getattr(w, 'paged_'+op)('x', *args, **args0, max_nodes=s.nodes, max_edges=s.edges)
                with legacy.workspace(expected=legacy.head) as w:
                    self.assertEqual(rev, getattr(w, op)('x', *args, layout='paged', **args0))
                if op == 'truncate':
                    del data[args[0]:]
                    data.extend(bytes(args[0]-len(data)))
                elif op == 'punch':
                    off, n = args
                    data[off:off+n] = bytes(min(n, len(data)-off))
                else:
                    off, buf = args
                    data.extend(bytes(max(0, off-len(data))))
                    data[off:off+len(buf)] = buf
                with dense.workspace(expected=dense.head) as w:
                    self.assertEqual(rev, w.put('x', bytes(data), **opts))
                self.assertEqual(p.head, legacy.head)
                self.assertEqual(p.head, dense.head)
                history.append((p.head, rev, bytes(data)))
            for head, expected, raw in history:
                item = p.resolve('x', 'alt', at=head)
                self.assertEqual((item.revision, item.read(0, len(raw)+1)), (expected, raw))
            p.verify(expected=p.head)

    def test_exact_caps_once_and_short_before_store(self):
        for op, args in [('truncate', (0,)), ('punch', (0, 1 << 40)), ('sparse_write', (0, b'y'))]:
            with MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', b'', rep='alt')
                with p.workspace(expected=p.head) as w:
                    rev = w.paged_sparse_write('x', (1 << 40)-1, b'x', rep='alt', expected=rev,
                                               max_nodes=1, max_edges=0)
                head = p.head
                s = self.shape(p, rev)
                for dn, de, reason in [(1, 0, 'node'), (0, 1, 'edge')]:
                    with self.assertRaisesRegex(ValueError, 'layout '+reason+' limit'), p.workspace(expected=head) as w:
                        with patch.object(w, '_store', side_effect=AssertionError('premature store')):
                            getattr(w, 'paged_'+op)('x', *args, expected=rev, rep='alt',
                                                    max_nodes=s.nodes-dn, max_edges=s.edges-de)
                    self.assertEqual(p.head, head)
                with p.workspace(expected=head) as w, patch.object(p, '_block', wraps=p._block) as block:
                    getattr(w, 'paged_'+op)('x', *args, expected=rev, rep='alt', max_nodes=s.nodes, max_edges=s.edges)
                    if op != 'sparse_write':  # No partial boundaries need rebuilding.
                        self.assertEqual(block.call_count, s.branches)
                        self.assertEqual(len({c.args[0] for c in block.call_args_list}), s.branches)
                self.assertEqual(p.resolve('x', 'alt', at=head).read((1 << 40)-1, 1), b'x')
                p.verify(expected=p.head)

    def test_refusals_and_legacy_errors(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'x', layout='paged')
                w.put('default', b'x')
                w.put('grouped', b'x', layout='grouped')
                w.put('other', b'x', kind='other')
                bad = w._store(None, [w._store(bytes(CHUNK))])
                pair = w._store(None, [bad, w._page_group(b'x', PAGE)])
                w._revision('mixed', 'native', 'bytes', '{}', (*pair, 2))
            head = p.head
            self.assertEqual(p.resolve('default').height, 0)
            for k in ('default', 'grouped', 'mixed', 'other'):
                expected = p.resolve(k).revision
                reason = 'paged edit requires plain bytes' if k == 'other' else 'tree does not match paged layout'
                with self.assertRaisesRegex(ValueError, reason), p.workspace(expected=head) as w:
                    w.paged_sparse_write(k, CHUNK, b'y', expected=expected, **self.limits)
                legacy = 'sparse edits require paged bytes' if k == 'other' else 'tree does not match paged layout'
                with self.assertRaisesRegex(ValueError, legacy), p.workspace(expected=head) as w:
                    w.sparse_write(k, CHUNK, b'y', expected=expected, layout='paged')
            for op, args in [('truncate', (2,)), ('punch', (0, 1)), ('sparse_write', (1, b'y'))]:
                with self.assertRaisesRegex(ValueError, 'sparse edits require paged bytes'), p.workspace(expected=head) as w:
                    getattr(w, op)('x', *args, expected=rev, layout='stream')
                with self.assertRaises(TypeError), p.workspace(expected=head) as w:
                    getattr(w, 'paged_'+op)('x', *args, expected=rev)
                with self.assertRaisesRegex(ValueError, 'stale revision'), p.workspace(expected=head) as w:
                    getattr(w, 'paged_'+op)('x', *args, expected='stale', max_nodes=0, max_edges=0)
            for n, e in [(True, 1), (32769, 1), (2, -1), (2, 262145)]:
                with self.assertRaisesRegex(ValueError, 'invalid layout limit'), p.workspace(expected=head) as w:
                    w.paged_truncate('x', 0, expected=rev, max_nodes=n, max_edges=e)
            for op, args, reason in [('truncate', (False,), 'invalid truncate'), ('punch', (0, 0), 'invalid punch'),
                                     ('sparse_write', (0, b''), 'invalid sparse write'),
                                     ('sparse_write', ((1 << 63)-1, b'x'), 'invalid sparse write end'),
                                     ('truncate', (1,), 'unchanged binding')]:
                for prefix, opts in [('', dict(layout='paged')), ('paged_', self.limits)]:
                    with self.assertRaisesRegex(ValueError, '^'+reason+'$'), p.workspace(expected=head) as w:
                        getattr(w, prefix+op)('x', *args, expected=rev, **opts)
            p.blocks = lambda key: self.fail('provider invoked')
            with self.assertRaisesRegex(ValueError, 'local package required'), p.workspace(expected=head) as w:
                w.paged_truncate('x', 0, expected=rev, **self.limits)
