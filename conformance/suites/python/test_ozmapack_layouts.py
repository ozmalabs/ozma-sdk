# SPDX-License-Identifier: MIT
"""Mixed OzmaPack layouts in memory and in disposable packages."""

import io
import random
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.ozmapack import CHUNK, DDL, FANOUT, MAGIC, Package, _hash


class MemoryPack(Package):
    """Use the SDK's actual catalog, writer, verifier and readers without a path."""

    def __init__(self, name='fixture'):
        self.id = name
        self.path = self.volume = self.blocks = self.keys = self._outer = None
        self.writable = True
        self.db = sqlite3.connect(':memory:', isolation_level=None)
        self.db.executescript(
            f'PRAGMA temp_store=MEMORY; PRAGMA application_id={MAGIC}; PRAGMA user_version=1;' + DDL
        )
        self.db.execute('INSERT INTO package VALUES(?)', (name,))
        self.db.execute('INSERT INTO generations VALUES(0,?,NULL)', (_hash(['generation', name, 0, None, []]),))


class ShortReads(io.BytesIO):
    def read(self, n):
        return super().read(min(n, 1023))


class Layouts(unittest.TestCase):
    def test_empty_ranges_do_not_load_blocks(self):
        from unittest.mock import patch

        with MemoryPack() as pack:
            with pack.workspace(expected=pack.head) as w:
                w.put('stream', bytes(32768))
                w.put('paged', bytes(CHUNK + 1), layout='paged')
                w.put('empty', b'')
            with patch.object(pack, '_block', side_effect=AssertionError('unexpected block fetch')):
                for key in ('stream', 'paged', 'empty'):
                    item = pack.resolve(key)
                    for offset, length in [(0, 0), (item.size, 1), (item.size + 1, 4096)]:
                        self.assertEqual(item.read(offset, length), b'')
                    for offset, length in [(-1, 0), (item.size, -1), (item.size, 8 * 1024**2 + 1)]:
                        with self.assertRaises(ValueError):
                            item.read(offset, length)

    def test_mixed_snapshot_and_reopen(self):
        data = random.Random(39).randbytes(CHUNK * 2 + 7)
        with TemporaryDirectory() as directory:
            for alignment in (None, 4096):
                path = Path(directory) / f'{alignment}.ozma'
                copy = path.with_suffix('.snapshot')
                with Package.create(path, alignment=alignment) as pack:
                    with pack.workspace(expected=pack.head) as writer:
                        writer.put('video', data)
                        rev = writer.put('index', data, layout='paged')
                    initial = pack.head
                    pack.snapshot(copy)
                with Package.open(path, writable=True) as pack:
                    with pack.workspace(expected=initial) as writer:
                        writer.patch('index', 4095, b'XY', expected=rev)
                    updated = pack.head
                for target, head, expected in [(copy, initial, data),
                                               (path, updated, data[:4095] + b'XY' + data[4097:])]:
                    with Package.open(target) as pack:
                        pack.verify(expected=head)
                        self.assertEqual(pack.resolve('video').read(0, len(data)), data)
                        self.assertEqual(pack.resolve('index').read(0, len(data)), expected)
                        self.assertEqual(pack.resolve('index', at=initial).read(0, len(data)), data)

    def test_original_vector_and_default(self):
        with MemoryPack('vector') as pack:
            with pack.workspace(expected=pack.head) as w:
                rev = w.put('greeting', b'hello')
            self.assertEqual(rev, '2a965f5d13b1a8347a5101a69c85f5499a720da1f4464e8095dfe72185b6b8fb')
            self.assertEqual(pack.head, 'c3173279e142b947dc03fa3ddf9c6bbd436a0d8681f8ddf7427e2601c7f88630')
        heads = []
        for options in ({}, {'layout': 'stream'}):
            with MemoryPack() as pack:
                with pack.workspace(expected=pack.head) as w:
                    w.put('bytes', b'x' * (CHUNK * FANOUT + 3), **options)
                heads.append(pack.head)
        self.assertEqual(heads[0], heads[1])

    def test_mixed_generation_range_and_patch(self):
        data = random.Random(71).randbytes(CHUNK * FANOUT + 19)
        with MemoryPack() as pack:
            with pack.workspace(expected=pack.head) as w:
                for layout in ('stream', 'paged'):
                    w.put(layout, data, layout=layout, metadata={'path': 'files/' + layout})
            point = pack.head
            old = pack.files()
            self.assertEqual(pack.resolve('stream').height + 1, pack.resolve('paged').height)
            current = data
            for offset in [0, 4095, CHUNK - 1, CHUNK * FANOUT - 1, len(data) - 2]:
                new = bytes(b ^ 255 for b in current[offset:offset + 2])
                current = current[:offset] + new + current[offset + 2:]
                with pack.workspace(expected=pack.head) as w:
                    for layout in ('stream', 'paged'):
                        w.patch(layout, offset, new, expected=pack.resolve(layout).revision)
                for file in pack.files().values():
                    self.assertEqual(file.read(offset, 3), current[offset:offset + 3])
                    self.assertEqual(file.read(len(data) + 1, 1), b'')
            for name, file in pack.files().items():
                self.assertEqual(file.read(0, len(data)), current)
                self.assertEqual(old[name].read(0, len(data)), data)
                self.assertEqual(pack.files(at=point)[name].point, old[name].point)
                with file.open() as stream:
                    stream.seek(CHUNK - 2)
                    self.assertEqual(stream.read(7), current[CHUNK - 2:CHUNK + 5])
            self.assertEqual(pack.verify(expected=pack.head)['changes'], 12)

    def test_boundaries_short_reads_and_replacement(self):
        for layout in ('stream', 'paged'):
            with self.subTest(layout=layout), MemoryPack() as pack:
                for size in [0, 1, 4095, 4096, 4097, CHUNK - 1, CHUNK, CHUNK + 1]:
                    data = random.Random(size).randbytes(size)
                    with pack.workspace(expected=pack.head) as w:
                        w.put('file', ShortReads(data), layout=layout)
                    self.assertEqual(pack.resolve('file').read(0, size + 1), data)
                before = pack.head
                with pack.workspace(expected=before) as w:
                    w.clone('copy', pack.resolve('file'))
                    w.retire('file')
                with self.assertRaises(KeyError):
                    pack.resolve('file')
                self.assertEqual(pack.resolve('copy').root, pack.resolve('file', at=before).root)
                pack.verify(expected=pack.head)

    def test_rollback_and_corrupt_leaf(self):
        for layout in ('stream', 'paged'):
            with self.subTest(layout=layout), MemoryPack() as pack:
                genesis = pack.head
                with pack.workspace(expected=genesis) as w:
                    rev = w.put('f', b'a' * CHUNK, layout=layout)
                head = pack.head
                with self.assertRaisesRegex(ValueError, 'stale generation'), pack.workspace(expected=genesis):
                    self.fail('opened stale workspace')
                for offset, payload, expected in [(0, b'b', 'wrong'), (-1, b'b', rev), (CHUNK, b'b', rev)]:
                    with self.assertRaises(ValueError), pack.workspace(expected=head) as w:
                        w.put('other', b'rollback', layout=layout)
                        w.patch('f', offset, payload, expected=expected)
                    self.assertEqual(pack.head, head)
                    self.assertEqual(pack.verify()['changes'], 1)
                pack.db.execute("UPDATE blocks SET data=x'00' WHERE length(data) >= 4096")
                with self.assertRaises(ValueError):
                    pack.resolve('f').read(0, 1)
                with self.assertRaises(ValueError):
                    pack.verify()

    def test_incompatible_requests_are_not_silently_changed(self):
        with MemoryPack() as pack:
            head = pack.head
            for opts in [{'layout': 'unknown'}, {'layout': None}, {'layout': 'paged', 'codec': object()},
                         {'layout': 'paged', 'reflink': True}, {'layout': 'paged', 'kind': 'org.ozma.frame/1'}]:
                with self.assertRaises(ValueError), pack.workspace(expected=head) as w:
                    w.put('file', b'a', **opts)
            self.assertEqual(pack.head, head)

    def test_paged_layout_reuses_untouched_pages_and_deduplicates(self):
        with MemoryPack() as pack:
            with pack.workspace(expected=pack.head) as w:
                rev = w.put('file', b'x' * CHUNK, layout='paged')
            self.assertEqual(pack.verify()['blocks'], 2)  # One shared page and one page list.
            with pack.workspace(expected=pack.head) as w:
                w.patch('file', 42, b'y', expected=rev)
            self.assertEqual(pack.verify()['blocks'], 4)
            self.assertEqual(pack.resolve('file').read(4096 + 42, 1), b'x')


if __name__ == '__main__':
    unittest.main()
