# SPDX-License-Identifier: MIT
"""Conversion between v1 file trees."""

import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk.ozmapack import CHUNK, FANOUT, PAGE, Package, Resource
from test_ozmapack_layouts import MemoryPack


class Relayout(unittest.TestCase):
    def test_convert_edit_and_reopen(self):
        data = random.Random(18).randbytes(CHUNK + 3)
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp) / 'asset.ozma'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        rev = w.put('asset', data)
                    original = p.head
                    with p.workspace(expected=original) as w:
                        rev = w.relayout('asset', layout='paged', expected=rev, max_bytes=len(data))
                    paged = p.head
                with Package.open(path, writable=True) as p:
                    with p.workspace(expected=paged) as w:
                        rev = w.punch('asset', CHUNK - 1, 3, layout='paged', expected=rev)
                    with p.workspace(expected=p.head) as w:
                        w.relayout('asset', layout='stream', expected=rev, max_bytes=len(data))
                    final = p.head
                with Package.open(path) as p:
                    p.verify(expected=final)
                    for point in (original, paged):
                        self.assertEqual(p.resolve('asset', at=point).read(0, len(data)), data)
                    self.assertEqual(p.resolve('asset').read(0, len(data)), data[:CHUNK - 1] + bytes(3) + data[-1:])

    def test_round_trip_and_canonical_shape(self):
        end = CHUNK * FANOUT
        body = random.Random(23).randbytes(end + 1)
        metadata = {'path': 'asset/data', 'tags': ['α', 3, True]}
        for size in (1, PAGE - 1, PAGE, PAGE + 1, CHUNK - 1, CHUNK, CHUNK + 1, end - 1, end, end + 1):
            with self.subTest(size=size), MemoryPack() as p:
                data = body[:size]
                with p.workspace(expected=p.head) as w:
                    first = w.put('item', data, rep='raw', metadata=metadata)
                    sibling = w.put('item', b'unchanged')
                    ref = w.put('reference', data, layout='paged')
                origin = p.head
                pinned = p.resolve('item', 'raw').pinned()
                with p.workspace(expected=origin) as w:
                    second = w.relayout('item', rep='raw', layout='paged', expected=first, max_bytes=size)
                middle = p.head
                self.assertNotEqual(first, second)
                current = p.resolve('item', 'raw')
                self.assertEqual(current.root, p.resolve('reference').root)
                self.assertEqual(current.metadata, metadata)
                self.assertEqual(current.read(0, size), data)
                with p.workspace(expected=middle) as w:
                    final = w.relayout('item', rep='raw', layout='stream', expected=second, max_bytes=size)
                self.assertEqual(first, final)
                self.assertEqual(p.resolve('item').revision, sibling)
                self.assertEqual(p.resolve('reference').revision, ref)
                self.assertEqual(pinned.read(0, size), data)
                self.assertEqual(p.resolve('item', 'raw', at=origin).revision, first)
                self.assertEqual(p.resolve('item', 'raw', at=middle).read(0, size), data)
                self.assertEqual([h['revision'] for h in p.history('item', 'raw')], [first, second, first])
                p.verify(expected=p.head)

    def test_sparse_limit_before_expansion(self):
        size = 1 << 40
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('f', b'')
            with p.workspace(expected=p.head) as w:
                rev = w.truncate('f', size, layout='paged', expected=rev)
            point = p.head
            with patch.object(p, '_block', side_effect=AssertionError('expanded sparse tree')):
                for limit in (size - 1, 0, -1, None, True, 1.0, 2**63):
                    with self.assertRaisesRegex(ValueError, 'logical byte limit'), p.workspace(expected=point) as w:
                        w.relayout('f', expected=rev, layout='stream', max_bytes=limit)
                with self.assertRaises(TypeError), p.workspace(expected=point) as w:
                    w.relayout('f', expected=rev, layout='stream')
            self.assertEqual(point, p.head)
            p.verify()

    def test_bounded_reads_and_sparse_contents(self):
        size = 8 * 1024**2 + 17
        read = Resource.read
        calls = []

        def bounded(resource, offset, length):
            self.assertLessEqual(length, CHUNK)
            calls.append(length)
            return read(resource, offset, length)

        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('f', b'hi', layout='paged')
            with p.workspace(expected=p.head) as w:
                rev = w.sparse_write('f', size - 2, b'ok', expected=rev, layout='paged')
            start = rev
            for target in ('stream', 'paged'):
                calls.clear()
                with patch.object(Resource, 'read', bounded), p.workspace(expected=p.head) as w:
                    rev = w.relayout('f', layout=target, expected=rev, max_bytes=size)
                self.assertEqual(sum(calls), size)
                f = p.resolve('f')
                self.assertEqual(f.read(0, 3), b'hi\0')
                self.assertEqual(f.read(CHUNK - 1, 4), bytes(4))
                self.assertEqual(f.read(size - 3, 4), b'\0ok')
            self.assertEqual(rev, start)
            p.verify()

    def test_rejections_and_batch_rollback(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('f', b'abc')
                empty = w.put('empty', b'')
                frame = w.put('frame', b'opaque', kind='org.ozma.frame/1')
            point = p.head
            for key, target, expected, error in [
                ('f', 'stream', rev, 'unchanged binding'), ('f', 'other', rev, 'unknown OzmaPack layout'),
                ('empty', 'paged', empty, 'empty resource'), ('frame', 'paged', frame, 'plain bytes'),
            ]:
                with self.assertRaisesRegex(ValueError, error), p.workspace(expected=point) as w:
                    w.relayout(key, layout=target, expected=expected, max_bytes=99)
            with p.workspace(expected=point) as w:
                current = w.relayout('f', layout='paged', expected=rev, max_bytes=3)
            point = p.head
            with self.assertRaisesRegex(ValueError, 'stale revision'), p.workspace(expected=point) as w:
                w.put('other', b'rollback')
                w.relayout('f', layout='stream', expected=rev, max_bytes=3)
            with self.assertRaises(KeyError):
                p.resolve('other')
            with self.assertRaisesRegex(ValueError, 'duplicate binding'), p.workspace(expected=point) as w:
                for _ in range(2):
                    w.relayout('f', layout='stream', expected=current, max_bytes=3)
            self.assertEqual(p.head, point)
            self.assertEqual(p.verify()['changes'], 4)

    def test_failure_after_first_region_rolls_back_blocks(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('f', b'x' * (CHUNK + 1))
            point = p.head
            count = lambda: p.db.execute('SELECT count(*) FROM blocks').fetchone()[0]
            before = count()
            read = Resource.read

            def fail(resource, offset, length):
                if offset:
                    self.assertGreater(count(), before)
                    raise OSError('interrupted')
                return read(resource, offset, length)

            with patch.object(Resource, 'read', fail), self.assertRaises(OSError), p.workspace(expected=point) as w:
                w.relayout('f', layout='paged', expected=rev, max_bytes=CHUNK + 1)
            self.assertEqual(count(), before)
            self.assertEqual(p.head, point)
            self.assertEqual(p.resolve('f').revision, rev)
            p.verify()
