# SPDX-License-Identifier: MIT
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack_file_growth import measure_file_growth


def observe(p, previous=(), **limits):
    opts = dict(expected_head=p.head, previous=previous, max_blocks=64, max_catalog_bytes=1 << 20)
    return measure_file_growth(p, 'test', **(opts | limits))


class FileGrowthTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'source'
        self.points = ()
        with Package.create(self.path, package_id='test', alignment=65536) as p:
            with self.assertRaises(ValueError):
                observe(p)
        for value in (b'abc', b'def', b'abc'):
            with Package.open(self.path) as p:
                self.points += (observe(p, self.points).point,)
            with Package.open(self.path, writable=True) as p:
                with p.workspace(expected=p.head) as w:
                    w.put('note', value)

    def test_restore_and_repack(self):
        before = sha256(self.path.read_bytes()).digest()
        dest = self.path.with_name('dest')
        with Package.open(self.path) as p:
            p.verify(expected=p.head)
            r = observe(p, self.points)
            self.assertEqual((r.retained_bytes, r.added_bytes, r.suffix), (6, 0, 0))
            self.assertEqual(r.superseded_catalogs, sum(c.length for c in self.points))
            self.assertEqual(self.path.stat().st_size, r.reserved + r.retained_bytes + r.block_gaps
                             + r.catalog_padding + r.superseded_catalogs + r.point.length)
            p.snapshot(dest, alignment=4096)
        self.assertEqual(before, sha256(self.path.read_bytes()).digest())
        with Package.open(dest) as p:
            fresh = observe(p)
            self.assertEqual(fresh.point.head, r.point.head)
            self.assertEqual((fresh.point.serial, fresh.superseded_catalogs, fresh.added_bytes), (0, 0, 6))
            with self.assertRaises(ValueError):
                observe(p, self.points)
        with Package.open(dest, writable=True) as p:
            with p.workspace(expected=fresh.point.head) as w:
                w.put('note', b'ghi')
        with Package.open(dest) as p:
            after = observe(p, (fresh.point,))
            self.assertEqual((after.point.serial, after.superseded_catalogs), (1, fresh.point.length))
            self.assertEqual((after.added_bytes, after.retained_bytes), (3, 9))
            # Right count and serial, wrong history: this was the source's genesis.
            with self.assertRaisesRegex(ValueError, 'checkpoint head mismatch'):
                observe(p, self.points[:1])

    def test_missing_reordered_and_altered_points_or_short_limits(self):
        a, b, c = self.points
        with Package.open(self.path) as p:
            for points in [(a, c), (b, a, c), (a, replace(b, head=c.head), c),
                           (replace(a, digest=bytes(32)), b, c), (a, replace(b, start=b.start+1), c)]:
                with self.assertRaises(ValueError):
                    observe(p, points)
            report = observe(p, self.points)
            size = report.superseded_catalogs + report.point.length
            self.assertEqual(observe(p, self.points, max_catalog_bytes=size, max_blocks=2), report)
            for bad in [dict(max_blocks=1), dict(max_catalog_bytes=size-1), dict(expected_head=a.head)]:
                with self.assertRaises(ValueError):
                    observe(p, self.points, **bad)

    def test_reopen_at_catalog_and_slot_sync_boundaries(self):
        # Inject a reported failure after the actual sync. This tests process-visible state only.
        sync = os.fsync
        for boundary in (1, 2):
            with self.subTest(boundary=boundary):
                path = self.path.with_name(f'copy-{boundary}')
                path.write_bytes(self.path.read_bytes())
                with Package.open(path) as p:
                    prior = observe(p, self.points)
                with Package.open(path, writable=True) as p:
                    count = 0

                    def interrupt(fd):
                        nonlocal count
                        sync(fd)
                        if fd == p.volume.file.fileno():
                            count += 1
                            if count == boundary:
                                raise OSError('interrupted publication')

                    with patch.object(os, 'fsync', interrupt), self.assertRaisesRegex(OSError, 'interrupted publication'):
                        with p.workspace(expected=p.head) as w:
                            w.put('note', b'new')
                points = self.points + ((prior.point,) if boundary == 2 else ())
                with Package.open(path) as p:
                    p.verify(expected=w.generation if boundary == 2 else prior.point.head)
                    seen = observe(p, points)
                    self.assertEqual(seen.point.serial, prior.point.serial + boundary - 1)
                    self.assertEqual(seen.suffix > 0, boundary == 1)
                    self.assertEqual(seen.published_end, seen.point.start + seen.point.length)
                    self.assertEqual(seen.file_length - seen.published_end, seen.suffix)
                    if boundary == 1:
                        self.assertEqual(seen.published_end, prior.point.start + prior.point.length)
                    else:
                        self.assertEqual(seen.published_end, seen.file_length)
                    self.assertEqual(p.resolve('note').read(0, 3), b'new' if boundary == 2 else b'abc')
                with Package.open(path, writable=True) as p:
                    with p.workspace(expected=seen.point.head) as follow:
                        follow.put('empty', b'')
                with Package.open(path) as p:
                    p.verify(expected=follow.generation)
                    final = observe(p, points + (seen.point,))
                    self.assertEqual((final.point.serial, final.suffix, final.added_bytes),
                                     (seen.point.serial + 1, 0, 0))


    def test_abort_suffix_and_stale_handle(self):
        with Package.open(self.path, writable=True) as p:
            with self.assertRaises(RuntimeError), p.workspace(expected=p.head) as w:
                w.put('other', b'not published')
                raise RuntimeError
        with Package.open(self.path) as p:
            r = observe(p, self.points)
            self.assertGreater(r.suffix, 0)
            self.assertEqual(r.file_length, r.point.start + r.point.length + r.suffix)
            with Package.open(self.path, writable=True) as writer:
                with writer.workspace(expected=writer.head) as w:
                    w.put('other', b'published')
            with self.assertRaises(ValueError):
                observe(p, self.points)

    def test_empty_extent_at_catalog_boundary(self):
        with Package.open(self.path) as p:
            prior = observe(p, self.points)
        with Package.open(self.path, writable=True) as p:
            with p.workspace(expected=p.head) as w:
                w.put('empty', b'')
        with Package.open(self.path) as p:
            points = self.points + (prior.point,)
            self.assertEqual(observe(p, points).added_bytes, 0)
            with self.assertRaises(ValueError):
                observe(p, points, max_blocks=2)
