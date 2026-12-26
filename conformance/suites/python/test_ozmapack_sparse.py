# SPDX-License-Identifier: MIT
"""Explicit paged-byte edits on v1 catalogs."""

import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk.ozmapack import CHUNK, PAGE, Package
from test_ozmapack_layouts import MemoryPack


class Sparse(unittest.TestCase):
    def test_interleaved_edits_against_dense_bytes(self):
        rng = random.Random(20261226)
        with MemoryPack() as p:
            model = bytearray()
            with p.workspace(expected=p.head) as w:
                rev = w.put('file', b'')
            for step in range(80):
                opts = dict(layout='paged', expected=rev)
                with p.workspace(expected=p.head) as w:
                    if step % 4 == 0:
                        start = rng.randrange(3 * CHUNK)
                        payload = rng.randbytes(rng.randrange(1, PAGE * 2))
                        rev = w.sparse_write('file', start, payload, **opts)
                        model.extend(bytes(max(0, start - len(model))))
                        model[start:start + len(payload)] = payload
                    elif step % 4 == 1:
                        start = rng.choice([i for i, value in enumerate(model) if value])
                        length = rng.randrange(1, CHUNK)
                        rev = w.punch('file', start, length, **opts)
                        model[start:start + length] = bytes(min(length, len(model) - start))
                    elif step % 4 == 2:
                        size = rng.choice([0, PAGE - 1, CHUNK, CHUNK + 1, 2 * CHUNK])
                        size += int(size == len(model))
                        rev = w.truncate('file', size, **opts)
                        del model[size:]
                        model.extend(bytes(size - len(model)))
                    else:
                        payload = rng.randbytes(37)
                        rev = w.append('file', payload, **opts)
                        model.extend(payload)
                self.assertEqual(p.resolve('file').read(0, len(model) + 1), model, step)
            p.verify(expected=p.head)

    def test_history_and_rollback_after_reopen(self):
        n = 1 << 40
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp) / 'disk.ozma'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        rev = w.put('disk', b'abc', layout='paged', metadata={'tag': 1})
                    with p.workspace(expected=p.head) as w:
                        rev = w.sparse_write('disk', n - 3, b'END', layout='paged', expected=rev)
                    point = p.head
                    with self.assertRaisesRegex(ValueError, 'stale revision'):
                        with p.workspace(expected=point) as w:
                            w.punch('disk', 1, n, layout='paged', expected=rev)
                            w.truncate('disk', 0, layout='paged', expected='stale')
                    self.assertEqual(p.head, point)
                with Package.open(path, writable=True) as p:
                    p.verify(expected=point)
                    with p.workspace(expected=point) as w:
                        rev = w.punch('disk', 1, n - 4, layout='paged', expected=rev)
                    with p.workspace(expected=p.head) as w:
                        rev = w.truncate('disk', n - 2, layout='paged', expected=rev)
                    with p.workspace(expected=p.head) as w:
                        rev = w.truncate('disk', n, layout='paged', expected=rev)
                    with p.workspace(expected=p.head) as w:
                        w.append('disk', b'!', layout='paged', expected=rev)
                    final = p.head
                with Package.open(path) as p:
                    p.verify(expected=final)
                    before, after = p.resolve('disk', at=point), p.resolve('disk')
                    self.assertEqual(before.read(0, 4), b'abc\0')
                    self.assertEqual(before.read(n - 4, 4), b'\0END')
                    self.assertEqual(after.read(0, 4), b'a\0\0\0')
                    self.assertEqual(after.read(n - 4, 8), b'\0E\0\0!')
                    self.assertEqual(after.metadata, {'tag': 1})

    def test_bounded_zero_tree_and_punch(self):
        n = 1 << 40
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('d', b'')
            with p.workspace(expected=p.head) as w, patch.object(w, '_store', wraps=w._store) as stores:
                rev = w.truncate('d', n, layout='paged', expected=rev)
                self.assertEqual(stores.call_count, 6)
            zero = p.resolve('d').root
            with self.assertRaisesRegex(ValueError, 'unchanged binding'), p.workspace(expected=p.head) as w:
                w.punch('d', 0, PAGE, layout='paged', expected=rev)
            with p.workspace(expected=p.head) as w:
                rev = w.sparse_write('d', n // 2 - 1, b'xy', layout='paged', expected=rev)
            with p.workspace(expected=p.head) as w, patch.object(w, '_store', wraps=w._store) as stores, \
                    patch.object(p, '_block', wraps=p._block) as loads:
                w.punch('d', PAGE, n - 2 * PAGE, layout='paged', expected=rev)
                self.assertLessEqual(stores.call_count, 20)
                self.assertLessEqual(loads.call_count, 32)
            self.assertEqual(p.resolve('d').root, zero)
            p.verify(expected=p.head)

    def test_shape_and_representation(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('d', b'x', rep='other', layout='paged')
            for size in (PAGE, CHUNK + 1, CHUNK * 64 + 1, CHUNK, 1, 0):
                with p.workspace(expected=p.head) as w:
                    rev = w.truncate('d', size, rep='other', layout='paged', expected=rev)
                    w.put('ref', b'x' + bytes(size - 1) if size else b'', layout='paged')
                self.assertEqual(p.resolve('d', 'other').root, p.resolve('ref').root)

    def test_rejections(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                w.put('d', b'abc', layout='paged')
                w.put('stream', bytes(CHUNK + 1))
                w.put('other', b'abc', layout='paged', kind='other')
                # Valid v1, noncanonical page group in the untouched first region.
                wrong = w._store(None, [w._store(bytes(CHUNK))])
                root = w._store(None, [wrong, w._page_group(b'x')])
                w._revision('mixed', 'native', 'bytes', '{}', (*root, 2))
            head = p.head
            for key in ('stream', 'mixed', 'other'):
                with self.assertRaises(ValueError), p.workspace(expected=head) as w:
                    w.sparse_write(key, CHUNK, b'z', layout='paged', expected=p.resolve(key).revision)
            rev = p.resolve('d').revision
            for method, args in [('truncate', (-1,)), ('truncate', (2**63,)), ('truncate', (3,)),
                                 ('punch', (True, 1)), ('punch', (0, 0)), ('punch', (4, 1)),
                                 ('sparse_write', (0, b'')), ('sparse_write', (2**63 - 1, b'!')),
                                 ('sparse_write', (0, bytes(8 * 1024**2 + 1)))]:
                with self.assertRaises(ValueError), p.workspace(expected=head) as w:
                    getattr(w, method)('d', *args, layout='paged', expected=rev)
            with self.assertRaises(ValueError), p.workspace(expected=head) as w:
                w.truncate('d', 5, layout='stream', expected=rev)
            with self.assertRaises(ValueError), p.workspace(expected=head) as w:
                w.patch('d', 3, b'!', expected=rev)
            p.verify(expected=head)
