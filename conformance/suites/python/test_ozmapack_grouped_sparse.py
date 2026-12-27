# SPDX-License-Identifier: MIT
import random
import unittest

from ozma_sdk.ozmapack import CHUNK, GROUP_LEAF, FANOUT
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import check_layout
from test_ozmapack_layouts import MemoryPack


class GroupedSparse(unittest.TestCase):
    limits = dict(max_nodes=32768, max_edges=262144)

    def test_dense_reference(self):
        rng = random.Random(718)
        with MemoryPack() as p, MemoryPack() as reference:
            model = bytearray(b'first')
            options = dict(rep='alt', metadata={'tag': 7}, layout='grouped')
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', bytes(model), **options)
            for i in range(64):
                old = bytes(model)
                point = p.head
                with p.workspace(expected=point) as w:
                    args = dict(self.limits, expected=rev, rep='alt')
                    if i % 4 == 0:
                        pos = rng.randrange(4*CHUNK)
                        data = rng.randbytes(rng.randrange(1, 2*GROUP_LEAF))
                        rev = w.grouped_sparse_write('x', pos, data, **args)
                        model.extend(bytes(max(0, pos-len(model))))
                        model[pos:pos+len(data)] = data
                    elif i % 4 == 1:
                        off = next(j for j, b in enumerate(model) if b)
                        n = rng.randrange(1, CHUNK)
                        rev = w.grouped_punch('x', off, n, **args)
                        model[off:off+n] = bytes(min(n, len(model)-off))
                    elif i % 4 == 2:
                        n = rng.choice((0, 1, GROUP_LEAF-1, GROUP_LEAF, GROUP_LEAF+1, CHUNK, CHUNK+1))
                        n += int(n == len(model))
                        rev = w.grouped_truncate('x', n, **args)
                        del model[n:]
                        model.extend(bytes(n-len(model)))
                    else:
                        rev = w.append('x', b'end', expected=rev, layout='grouped', rep='alt')
                        model.extend(b'end')
                self.assertEqual(p.resolve('x', 'alt', at=point).read(0, len(old)), old)
                self.assertEqual(p.resolve('x', 'alt').read(0, len(model)+1), model)
                with reference.workspace(expected=reference.head) as w:
                    self.assertEqual(rev, w.put('x', bytes(model), **options))
            p.verify(expected=p.head)

    def test_capacity_and_wrapper(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'')
            for n in (1, GROUP_LEAF, CHUNK-1, CHUNK, CHUNK+1, CHUNK*FANOUT-1,
                      CHUNK*FANOUT, CHUNK*FANOUT+1, CHUNK, GROUP_LEAF+1, 0):
                with p.workspace(expected=p.head) as w:
                    rev = w.grouped_truncate('x', n, expected=rev, **self.limits)
                    w.put('gold', bytes(n), layout='grouped')
                self.assertEqual(p.resolve('x').root, p.resolve('gold').root)
                self.assertEqual(p.resolve('x').height, p.resolve('gold').height)

    def test_exact_work_and_rollback(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'x'*(CHUNK+5), layout='grouped')
            head = p.head
            shape = check_layout(p, p.id, Pin(head, 'x', 'native', rev))
            for dn, de in ((1, 0), (0, 1)):
                with self.assertRaisesRegex(ValueError, 'limit'), p.workspace(expected=head) as w:
                    w.grouped_punch('x', 0, 1, expected=rev, max_nodes=shape.nodes-dn, max_edges=shape.edges-de)
            with self.assertRaisesRegex(ValueError, 'stale revision'), p.workspace(expected=head) as w:
                w.grouped_punch('x', 0, 1, expected=rev, max_nodes=shape.nodes, max_edges=shape.edges)
                w.grouped_truncate('x', 0, expected='stale', **self.limits)
            self.assertEqual((p.head, p.resolve('x').revision), (head, rev))
            with p.workspace(expected=head) as w:
                w.grouped_punch('x', 0, 1, expected=rev, max_nodes=shape.nodes, max_edges=shape.edges)
            with self.assertRaisesRegex(ValueError, 'stale revision'), p.workspace(expected=p.head) as w:
                w.grouped_sparse_write('x', 1, b'z', expected=rev, **self.limits)

    def test_no_implicit_conversion(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                w.put('default', b'x')
                w.put('paged', b'x', layout='paged')
                w.put('other', b'x', kind='other')
                w.put('grouped', b'x', layout='grouped')
                # Correct height and wrapper but wrong first region away from the edit.
                bad = w._store(None, [w._store(bytes(CHUNK))])
                region = w._page_group(b'x', GROUP_LEAF)
                wrapped = w._store(None, [w._store(None, [bad, region])])
                w._revision('mixed', 'native', 'bytes', '{}', (*wrapped, 3))
            self.assertEqual(p.resolve('default').height, 0)
            for k in ('default', 'paged', 'other', 'mixed'):
                for op, args in [('grouped_sparse_write', (CHUNK, b'z')), ('grouped_punch', (0, 1)),
                                 ('grouped_truncate', (0,))]:
                    with self.assertRaises(ValueError), p.workspace(expected=p.head) as w:
                        getattr(w, op)(k, *args, expected=p.resolve(k).revision, **self.limits)
            rev = p.resolve('grouped').revision
            for op, args in [('truncate', (2,)), ('punch', (0, 1)), ('sparse_write', (1, b'!'))]:
                for layout in ('grouped', 'paged'):
                    with self.assertRaises(ValueError), p.workspace(expected=p.head) as w:
                        getattr(w, op)('grouped', *args, layout=layout, expected=rev)
            p.verify(expected=p.head)

    def test_input_limits_and_noops(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'\0', layout='grouped')
            for op, args in [('truncate', (True,)), ('truncate', (1,)), ('truncate', (1 << 63,)),
                             ('punch', (0, 1)), ('punch', (1, 2)), ('punch', (0, 0)), ('punch', (-1, 1)),
                             ('sparse_write', (0, b'')), ('sparse_write', (0, bytes((8 << 20)+1))),
                             ('sparse_write', ((1 << 63)-1, b'x')), ('sparse_write', (True, b'x'))]:
                with self.assertRaises(ValueError), p.workspace(expected=p.head) as w:
                    getattr(w, 'grouped_'+op)('x', *args, expected=rev, **self.limits)
            for changes in (dict(max_nodes=True), dict(max_edges=-1), dict(max_nodes=32769), dict(max_edges=262145)):
                with self.assertRaises(ValueError), p.workspace(expected=p.head) as w:
                    w.grouped_truncate('x', 2, expected=rev, **(self.limits | changes))

    def test_maximum_write_and_signed_end(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'')
            data = b'Z'*(8 << 20)
            end = (1 << 63)-1
            start = end-len(data)
            with p.workspace(expected=p.head) as w:
                rev = w.grouped_sparse_write('x', start, data, expected=rev, **self.limits)
            point = p.head
            self.assertEqual(p.resolve('x').size, end)
            self.assertEqual(p.resolve('x').read(start-1, 3), b'\0ZZ')
            self.assertEqual(p.resolve('x').read(end-3, 9), b'ZZZ')
            with p.workspace(expected=p.head) as w:
                w.grouped_punch('x', start, end, expected=rev, **self.limits)
            self.assertEqual(p.resolve('x').read(end-3, 9), bytes(3))
            self.assertEqual(p.resolve('x', at=point).read(end-3, 9), b'ZZZ')
            p.verify(expected=p.head)

    def test_local_input_required(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'x', layout='grouped')
            p.blocks = lambda key: self.fail('provider invoked')
            with self.assertRaisesRegex(ValueError, 'local package'), p.workspace(expected=p.head) as w:
                w.grouped_sparse_write('x', 1, b'y', expected=rev, **self.limits)
