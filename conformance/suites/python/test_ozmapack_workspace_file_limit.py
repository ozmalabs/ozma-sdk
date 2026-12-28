# SPDX-License-Identifier: MIT
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK


class WorkspaceFileLimit(unittest.TestCase):
    def test_compact(self):
        with TemporaryDirectory() as tmp, Package.create(Path(tmp)/'p') as p:
            with self.assertRaisesRegex(ValueError, 'requires aligned'), p.workspace(expected=p.head, max_file_bytes=0):
                self.fail()
            with p.workspace(expected=p.head, max_file_bytes=None) as w:
                w.put('x', b'A')

    def test_validation_import_and_retry(self):
        with TemporaryDirectory() as tmp, Package.create(Path(tmp)/'p', alignment=4096) as p:
            for cap in (True, -1, 1.0, '1', 2**63):
                with self.assertRaisesRegex(ValueError, 'invalid file byte limit'), p.workspace(expected=p.head, max_file_bytes=cap):
                    self.fail()
            with self.assertRaisesRegex(ValueError, 'physical import disabled'), p.workspace(expected=p.head, max_file_bytes=2**30) as w:
                w.put('x', b'A', reflink=True)
            self.assertIsNone(p.volume._max_file_bytes)
            with p.workspace(expected=p.head) as w:
                w.put('x', b'A')

    def test_payload_boundaries_and_existing_suffix(self):
        for a in (4096, 65536):
            with self.subTest(alignment=a), TemporaryDirectory() as tmp:
                path = Path(tmp)/'p'
                with Package.create(path, alignment=a) as p:
                    with p.workspace(expected=p.head) as w:
                        rev = w.put('x', b'A')
                    head, size = p.head, path.stat().st_size
                    first = (size+a-1)//a*a + CHUNK
                    for limit, end in ((first-1, size), (first, first)):
                        with self.assertRaisesRegex(ValueError, '^file byte limit$'), p.workspace(expected=head, max_file_bytes=limit) as w:
                            w.stream_sparse_write('x', 0, b'B'*CHUNK+b'C', expected=rev, max_nodes=8, max_edges=8)
                        self.assertEqual(path.stat().st_size, end)
                        self.assertEqual(p.head, head)
                        self.assertIsNone(p.volume._max_file_bytes)
                    unchanged = path.read_bytes()
                    with self.assertRaisesRegex(ValueError, '^file byte limit$'), p.workspace(expected=head, max_file_bytes=first-1):
                        self.fail()
                    self.assertEqual(path.read_bytes(), unchanged)
                    self.assertIsNone(p.volume._max_file_bytes)
                    with Package.open(path) as check:
                        check.verify(expected=head)
                        self.assertEqual(check.resolve('x').read(0, 1), b'A')
                    with p.workspace(expected=head) as w:
                        self.assertEqual(path.stat().st_size, size)
                        w.put('x', b'B'*CHUNK+b'C')
                    self.assertGreater(path.stat().st_size, first)

    def test_catalog_refusal_after_append_and_second_binding(self):
        for alignment in (4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path, trial = Path(tmp)/'p', Path(tmp)/'trial'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        rev = w.put('x', b'A')
                        w.put('y', b'B')
                    head = p.head

                def batch(p, limit):
                    with p.workspace(expected=head, max_file_bytes=limit) as w:
                        w.bounded_append('x', b'C', layout='stream', expected=rev,
                                         max_edges=0, max_leaf_bytes=1)
                        w.put('y', b'D')

                trial.write_bytes(path.read_bytes())
                with Package.open(trial, writable=True) as p:
                    batch(p, None)
                    expected = p.head
                end = trial.stat().st_size
                with Package.open(path, writable=True) as p:
                    with self.assertRaisesRegex(ValueError, '^file byte limit$'):
                        batch(p, end - 1)
                    self.assertFalse(p.writable)
                    self.assertGreater(path.stat().st_size, p.volume.end)
                    self.assertLess(path.stat().st_size, end)
                with Package.open(path, writable=True) as p:
                    p.verify(expected=head)
                    self.assertEqual(p.resolve('x').read(0, 1), b'A')
                    self.assertEqual(p.resolve('y').read(0, 1), b'B')
                    batch(p, end)
                    self.assertEqual(path.stat().st_size, end)
                with Package.open(path) as p:
                    p.verify(expected=expected)
                    self.assertEqual(p.resolve('x').read(0, 2), b'AC')
                    self.assertEqual(p.resolve('y').read(0, 1), b'D')

    def test_catalog_boundary_zero_store_reversion(self):
        for a in (4096, 65536):
            with self.subTest(alignment=a), TemporaryDirectory() as tmp:
                path, trial = Path(tmp)/'p', Path(tmp)/'trial'
                with Package.create(path, alignment=a) as p:
                    with p.workspace(expected=p.head) as w:
                        original = w.put('x', b'A')
                    with p.workspace(expected=p.head) as w:
                        changed = w.put('x', b'B')
                    head = p.head

                def revert(p, limit=None):
                    with p.workspace(expected=head, max_file_bytes=limit) as w:
                        rev = w.stream_sparse_write('x', 0, b'A', expected=changed, max_nodes=8, max_edges=8,
                                                    max_new_blocks=0, max_new_bytes=0)
                        self.assertEqual(rev, original)

                before = path.read_bytes()
                trial.write_bytes(before)
                with Package.open(trial, writable=True) as p:
                    revert(p)
                end = trial.stat().st_size
                self.assertGreater(end, len(before))
                with Package.open(path, writable=True) as p:
                    with self.assertRaisesRegex(ValueError, '^file byte limit$'):
                        revert(p, end-1)
                    self.assertFalse(p.writable)
                    self.assertIsNone(p.volume._max_file_bytes)
                    self.assertEqual(path.read_bytes(), before)
                with Package.open(path, writable=True) as p:
                    p.verify(expected=head)
                    revert(p, end)
                    self.assertIsNone(p.volume._max_file_bytes)
                    self.assertEqual(path.stat().st_size, end)
                with Package.open(path) as p:
                    self.assertNotEqual(p.head, head)
                    self.assertEqual(p.resolve('x').revision, original)
                    self.assertEqual(p.resolve('x', at=head).read(0, 1), b'B')
                    p.verify(expected=p.head)

    def test_competing_handles_capped_workspace(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'p'
            with Package.create(path, alignment=4096) as p:
                with p.workspace(expected=p.head) as w:
                    w.put('x', b'A')
                head = p.head
            with Package.open(path, writable=True) as first, Package.open(path, writable=True) as second:
                self.assertEqual(first.head, head)
                self.assertEqual(second.head, head)
                with first.workspace(expected=head, max_file_bytes=2**30) as w:
                    with self.assertRaises(BlockingIOError):
                        with second.workspace(expected=head, max_file_bytes=2**30):
                            self.fail()
                    w.put('x', b'B')
                new_head = first.head
                with self.assertRaisesRegex(ValueError, 'stale volume'):
                    with second.workspace(expected=head, max_file_bytes=2**30):
                        self.fail()
            with Package.open(path) as check:
                check.verify(expected=new_head)
                self.assertEqual(check.resolve('x').read(0, 1), b'B')
