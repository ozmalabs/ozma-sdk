# SPDX-License-Identifier: MIT
"""Native append on v1 catalogs."""

import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk.ozmapack import CHUNK, FANOUT, PAGE, Package, Workspace
from test_ozmapack_layouts import MemoryPack


class Append(unittest.TestCase):
    def test_mixed_append_after_reopen(self):
        prefix = b'x' * (CHUNK - 1)
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp) / 'mixed.ozma'
                with Package.create(path, alignment=alignment) as pack:
                    with pack.workspace(expected=pack.head) as writer:
                        revisions = {name: writer.put(name, prefix, layout=name)
                                     for name in ('stream', 'paged')}
                    initial = pack.head
                with Package.open(path, writable=True) as pack:
                    with pack.workspace(expected=initial) as writer:
                        for name, revision in revisions.items():
                            writer.append(name, b'ABC', layout=name, expected=revision)
                    updated = pack.head
                with Package.open(path) as pack:
                    pack.verify(expected=updated)
                    for name in revisions:
                        self.assertEqual(pack.resolve(name).read(CHUNK - 2, 5), b'xABC')
                        self.assertEqual(pack.resolve(name, at=initial).read(CHUNK - 2, 5), b'x')

    def test_exact_put_identity_and_history(self):
        end = CHUNK * FANOUT
        data = random.Random(123).randbytes(end + CHUNK + 17)
        sizes = [1, PAGE - 1, PAGE, PAGE + 1, CHUNK - 1, CHUNK, CHUNK + 1,
                 end - 1, end, end + 1, len(data)]
        for layout in ('stream', 'paged'):
            with self.subTest(layout=layout), MemoryPack() as p, MemoryPack() as reference:
                opts = dict(layout=layout, rep='raw', metadata={'path': 'logs/a', 'tag': 123})
                with p.workspace(expected=p.head) as w:
                    rev = w.put('f', b'', **opts)
                for size in sizes:
                    point = p.head
                    old = p.resolve('f', 'raw').pinned()
                    with p.workspace(expected=point) as w:
                        rev = w.append('f', data[old.size:size], expected=rev, rep='raw', layout=layout)
                    with reference.workspace(expected=reference.head) as w:
                        self.assertEqual(rev, w.put('f', data[:size], **opts))
                    self.assertEqual(old.read(0, size), data[:old.size])
                    self.assertEqual(p.resolve('f', 'raw', at=point).size, old.size)
                    self.assertEqual(p.resolve('f', 'raw').read(0, size + 1), data[:size])
                self.assertEqual(p.verify(expected=p.head)['changes'], 1 + len(sizes))

    def test_completed_root_shared_and_short_tail_bounded(self):
        for layout in ('stream', 'paged'):
            with self.subTest(layout=layout), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('f', b'x' * (CHUNK * FANOUT), layout=layout)
                prior = p.resolve('f')
                with patch.object(p, 'block', wraps=p.block) as reads, patch.object(
                    Workspace, '_tree', side_effect=AssertionError('rebuilt tree')
                ):
                    with p.workspace(expected=p.head) as w:
                        rev = w.append('f', b'a', layout=layout, expected=rev)
                    reads.assert_not_called()
                    edge = p.resolve('f')
                    with p.workspace(expected=p.head) as w:
                        w.append('f', b'b', layout=layout, expected=rev)
                    self.assertEqual(reads.call_count, edge.height + 1)
                now = p.resolve('f')
                self.assertEqual(p._block(now.root, now.size, now.height)[0], [prior.root, prior.size])
                self.assertEqual(now.read(prior.size - 1, 3), b'xab')
                p.verify()

    def test_refusals_and_rollback(self):
        for layout, wrong in [('stream', 'paged'), ('paged', 'stream')]:
            with self.subTest(layout=layout), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('f', b'original', layout=layout)
                    special = w.put('special', b'a', kind='other')
                point = p.head
                before = p.db.execute('SELECT count(*) FROM blocks').fetchone()
                for name, data, choice, expected in [
                    ('f', b'', layout, rev), ('f', bytearray(b'a'), layout, rev),
                    ('f', bytes(8 * 1024**2 + 1), layout, rev), ('f', b'x', wrong, rev),
                    ('f', b'x', 'unknown', rev), ('f', b'x', layout, 'stale'),
                    ('special', b'x', layout, special),
                ]:
                    with self.assertRaises(ValueError), p.workspace(expected=point) as w:
                        w.append(name, data, expected=expected, layout=choice)
                with self.assertRaisesRegex(ValueError, 'duplicate binding'), p.workspace(expected=point) as w:
                    w.append('f', b'ab', expected=rev, layout=layout)
                    w.append('f', b'c', expected=rev, layout=layout)
                self.assertEqual(p.head, point)
                self.assertEqual(p.db.execute('SELECT count(*) FROM blocks').fetchone(), before)
                self.assertEqual(p.verify()['changes'], 2)

    def test_mixed_patch_append_and_corrupt_tail(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                for name in ('stream', 'paged'):
                    w.put(name, b'x' * (CHUNK + 1), layout=name)
            with p.workspace(expected=p.head) as w:
                for name in ('stream', 'paged'):
                    w.patch(name, CHUNK, b'z', expected=p.resolve(name).revision)
            with p.workspace(expected=p.head) as w:
                for name in ('stream', 'paged'):
                    w.append(name, b'!', expected=p.resolve(name).revision, layout=name)
            p.verify()
            point = p.head
            p.db.execute("UPDATE blocks SET data=x'0000' WHERE length(data)=2")
            for name in ('stream', 'paged'):
                with self.assertRaisesRegex(ValueError, 'corrupt block'), p.workspace(expected=point) as w:
                    w.append(name, b'?', expected=p.resolve(name).revision, layout=name)
                self.assertEqual(p.head, point)


if __name__ == '__main__':
    unittest.main()
