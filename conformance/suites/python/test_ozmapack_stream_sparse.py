# SPDX-License-Identifier: MIT
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.ozmapack import CHUNK, FANOUT, Package
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import check_layout
from test_ozmapack_layouts import MemoryPack


class StreamSparse(unittest.TestCase):
    limits = dict(max_nodes=32768, max_edges=262144)

    def test_first_leaf_and_capacity(self):
        with MemoryPack() as p, MemoryPack() as reference:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'', layout='paged')  # Empty v1 is neutral.
            sizes = (1, CHUNK-1, CHUNK, CHUNK+1, CHUNK*FANOUT-1, CHUNK*FANOUT,
                     CHUNK*FANOUT+1, CHUNK+1, CHUNK, 1, 0)
            for size in sizes:
                before = p.resolve('x')
                limits = dict(max_nodes=1, max_edges=0) if before.size <= CHUNK else self.limits
                with p.workspace(expected=p.head) as w:
                    rev = w.stream_truncate('x', size, expected=rev, **limits)
                with reference.workspace(expected=reference.head) as w:
                    self.assertEqual(rev, w.put('x', bytes(size)))
                item = p.resolve('x')
                self.assertEqual(item.height == 0, size <= CHUNK)
                self.assertEqual(item.root, reference.resolve('x').root)
                self.assertEqual(item.read(size, 1), b'')
            p.verify(expected=p.head)

    def test_dense_model(self):
        rng = random.Random(847)
        with MemoryPack() as p, MemoryPack() as reference:
            opts = dict(rep='raw', metadata={'v': 1})
            data = bytearray(b'abc')
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', bytes(data), **opts)
            for i in range(80):
                args = dict(self.limits, expected=rev, rep='raw')
                old, head = bytes(data), p.head
                with p.workspace(expected=head) as w:
                    if i % 4 == 0:
                        off = rng.randrange(5*CHUNK)
                        raw = rng.randbytes(rng.randrange(1, CHUNK+3))
                        rev = w.stream_sparse_write('x', off, raw, **args)
                        data.extend(bytes(max(0, off-len(data))))
                        data[off:off+len(raw)] = raw
                    elif i % 4 == 1:
                        off = next(j for j, b in enumerate(data) if b)
                        n = rng.randrange(1, 3*CHUNK)
                        rev = w.stream_punch('x', off, n, **args)
                        data[off:off+n] = bytes(min(n, len(data)-off))
                    elif i % 4 == 2:
                        n = rng.choice((0, 1, CHUNK-1, CHUNK, CHUNK+1, 3*CHUNK))
                        n += int(n == len(data))
                        rev = w.stream_truncate('x', n, **args)
                        del data[n:]
                        data.extend(bytes(n-len(data)))
                    else:
                        rev = w.append('x', b'tail', layout='stream', expected=rev, rep='raw')
                        data.extend(b'tail')
                with reference.workspace(expected=reference.head) as w:
                    self.assertEqual(rev, w.put('x', bytes(data), **opts))
                self.assertEqual(p.resolve('x', 'raw', at=head).read(0, len(old)+1), old)
                self.assertEqual(p.resolve('x', 'raw').read(0, len(data)+1), data)
            p.verify(expected=p.head)

    def test_nonempty_layout_refusals(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                for name in ('stream', 'paged', 'grouped'):
                    w.put(name, b'x', layout=name)
                w.put('other', b'x', kind='other')
                # Valid v1 size and height but noncanonical first leaf away from the edit.
                root = w._store(None, [w._store(b'a'), w._store(bytes(CHUNK))])
                w._revision('mixed', 'native', 'bytes', '{}', (*root, 1))
            for key in ('paged', 'grouped', 'other', 'mixed'):
                for op, args in [('stream_truncate', (0,)), ('stream_punch', (0, 1)),
                                 ('stream_sparse_write', (CHUNK, b'y'))]:
                    with self.assertRaises(ValueError), p.workspace(expected=p.head) as w:
                        getattr(w, op)(key, *args, expected=p.resolve(key).revision, **self.limits)
            rev = p.resolve('stream').revision
            for op, args in [('truncate', (2,)), ('punch', (0, 1)), ('sparse_write', (2, b'x'))]:
                for layout in ('stream', 'paged'):
                    with self.assertRaises(ValueError), p.workspace(expected=p.head) as w:
                        getattr(w, op)('stream', *args, layout=layout, expected=rev)
                with self.assertRaises(ValueError), p.workspace(expected=p.head) as w:
                    getattr(w, 'grouped_'+op)('stream', *args, expected=rev, **self.limits)
            p.verify(expected=p.head)

    def test_source_caps_stale_and_rollback(self):
        for alignment in (None, 4096):
            with TemporaryDirectory() as tmp:
                path = Path(tmp)/'volume'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        rev = w.put('x', bytes(CHUNK)+b'x')
                    head = p.head
                    shape = check_layout(p, p.id, Pin(head, 'x', 'native', rev))
                    for dn, de in ((1, 0), (0, 1)):
                        with self.assertRaisesRegex(ValueError, 'limit'), p.workspace(expected=head) as w:
                            w.stream_punch('x', CHUNK, 1, expected=rev, max_nodes=shape.nodes-dn, max_edges=shape.edges-de)
                    with self.assertRaisesRegex(ValueError, 'stale revision'), p.workspace(expected=head) as w:
                        w.stream_sparse_write('x', CHUNK-1, b'abc', expected=rev, **self.limits)
                        w.stream_truncate('x', 0, expected='stale', **self.limits)
                with Package.open(path, writable=True) as p:
                    self.assertEqual(p.head, head)
                    self.assertEqual(p.resolve('x').read(CHUNK-1, 3), b'\0x')
                    with p.workspace(expected=head) as w:
                        w.stream_punch('x', CHUNK, 1, expected=rev, max_nodes=shape.nodes, max_edges=shape.edges)
                    with self.assertRaisesRegex(ValueError, 'stale revision'), p.workspace(expected=p.head) as w:
                        w.stream_sparse_write('x', 1, b'y', expected=rev, **self.limits)
                    with self.assertRaisesRegex(ValueError, 'stale generation'), p.workspace(expected=head):
                        self.fail('stale writer entered')
                    self.assertEqual(p.resolve('x', at=head).read(CHUNK, 1), b'x')
                    p.verify(expected=p.head)

    def test_maximum_write_and_signed_end(self):
        end = (1 << 63)-1
        data = b'X'*(8 << 20)
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'')
            with p.workspace(expected=p.head) as w:
                rev = w.stream_sparse_write('x', end-len(data), data, expected=rev, max_nodes=1, max_edges=0)
            point = p.head
            self.assertEqual(p.resolve('x').size, end)
            self.assertEqual(p.resolve('x').read(end-len(data)-1, 3), b'\0XX')
            self.assertEqual(p.resolve('x').read(end-2, 5), b'XX')
            with p.workspace(expected=point) as w:
                rev = w.stream_punch('x', end-len(data), end, expected=rev, **self.limits)
            self.assertEqual(p.resolve('x').read(end-2, 5), bytes(2))
            self.assertEqual(p.resolve('x', at=point).read(end-2, 5), b'XX')
            with p.workspace(expected=p.head) as w:
                w.stream_truncate('x', 0, expected=rev, **self.limits)
            self.assertEqual(p.resolve('x').height, 0)
            p.verify(expected=p.head)

    def test_invalid_inputs_and_noops(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'\0')
            for op, args in [('truncate', (1,)), ('truncate', (False,)), ('truncate', (1 << 63,)),
                             ('punch', (0, 0)), ('punch', (0, 1)), ('punch', (1, 1)), ('punch', (-1, 1)),
                             ('sparse_write', (0, b'')), ('sparse_write', (0, b'\0')),
                             ('sparse_write', (True, b'x')), ('sparse_write', ((1 << 63)-1, b'x')),
                             ('sparse_write', (0, bytes((8 << 20)+1)))]:
                with self.assertRaises(ValueError), p.workspace(expected=p.head) as w:
                    getattr(w, 'stream_'+op)('x', *args, expected=rev, **self.limits)
            for n, e in ((0, 0), (True, 0), (32769, 0), (1, -1), (1, 262145)):
                with self.assertRaises(ValueError), p.workspace(expected=p.head) as w:
                    w.stream_truncate('x', 0, expected=rev, max_nodes=n, max_edges=e)
            p.blocks = lambda k: self.fail('external access')
            with self.assertRaisesRegex(ValueError, 'local package'), p.workspace(expected=p.head) as w:
                w.stream_truncate('x', 0, expected=rev, **self.limits)
