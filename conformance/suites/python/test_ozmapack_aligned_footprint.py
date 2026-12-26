# SPDX-License-Identifier: MIT
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_disk import Volume
from ozma_sdk.ozmapack_relayout_estimate import estimate_aligned_relayout, estimate_relayout


LIMITS = dict(max_bytes=1 << 20, max_blocks=256, max_operations=1024)


def estimate(p, pin, layout='paged', **limits):
    return estimate_aligned_relayout(p, p.id, pin, layout=layout, **(LIMITS | limits))


def seed(p, data=b'a'*131072+b'!'):
    with p.workspace(expected=p.head) as w:
        rev = w.put('asset', data, rep='raw')
    return Pin(p.head, 'asset', 'raw', rev)


class AlignedFootprintTests(unittest.TestCase):
    def test_order_repeats_and_short_last_block(self):
        for alignment in (4096, 65536, 131072):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                with Package.create(Path(tmp)/'p', alignment=alignment) as p:
                    pin = seed(p)
                    cost = estimate(p, pin)
                    e = cost.estimate
                    self.assertEqual(e, estimate_relayout(p, p.id, pin, layout='paged', **LIMITS))
                    self.assertGreater(e.emissions, e.output_blocks)
                    exact = dict(max_bytes=e.logical_bytes, max_blocks=e.output_blocks, max_operations=e.operations)
                    self.assertEqual(estimate(p, pin, **exact), cost)
                    for key, value in exact.items():
                        with self.assertRaisesRegex(ValueError, 'limit'):
                            estimate(p, pin, **(exact | {key: value-1}))
                    unchanged = estimate(p, pin, 'stream')
                    self.assertTrue(unchanged.estimate.unchanged)
                    self.assertIsNone(unchanged.catalog_start)
                    self.assertEqual(unchanged.block_end, unchanged.committed_end)
                    with p.workspace(expected=p.head) as w:
                        w.relayout('asset', rep='raw', expected=pin.revision, layout='paged', max_bytes=e.logical_bytes)
                        self.assertEqual(p.volume.cursor, cost.block_end)
                    self.assertEqual(p.volume.start, cost.catalog_start)
                    self.assertEqual(cost.block_end + cost.catalog_padding, cost.catalog_start)
                    self.assertEqual(cost.committed_end + e.new_bytes + cost.block_gaps, cost.block_end)
                    r = p.resolve('asset', 'raw')
                    back = estimate(p, replace(pin, generation=p.head, revision=r.revision), 'stream')
                    self.assertFalse(back.estimate.unchanged)
                    self.assertEqual((back.estimate.new_bytes, back.block_gaps), (0, 0))
                    with p.workspace(expected=p.head) as w:
                        w.relayout('asset', rep='raw', expected=r.revision, layout='stream', max_bytes=e.logical_bytes)
                    self.assertEqual(back.catalog_start, p.volume.start)

    def test_aborted_suffix_and_no_writes(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'p'
            with Package.create(path, alignment=65536) as p:
                pin = seed(p)
                end = p.volume.end
                with self.assertRaises(RuntimeError), p.workspace(expected=p.head) as w:
                    w.put('unpublished', b'b'*300000)
                    raise RuntimeError('abort')
                self.assertGreater(path.stat().st_size, end)
                cost = estimate(p, pin)
                self.assertEqual(cost.committed_end, end)
            before = sha256(path.read_bytes()).digest()
            with Package.open(path) as p:
                sql = []
                p.db.set_trace_callback(sql.append)
                with patch.object(Volume, 'begin', self.fail), patch.object(Volume, 'write', self.fail), \
                        patch.object(Volume, 'publish', self.fail):
                    self.assertEqual(estimate(p, pin), cost)
                self.assertTrue(sql and all(s.startswith(('SELECT ', 'PRAGMA data_version')) for s in sql))
                self.assertFalse(p.db.in_transaction or p.db.total_changes)
            self.assertEqual(sha256(path.read_bytes()).digest(), before)
            with Package.open(path, writable=True) as p:
                with p.workspace(expected=pin.generation) as w:
                    w.relayout('asset', rep='raw', expected=pin.revision, layout='paged', max_bytes=131073)
                self.assertEqual(p.volume.start, cost.catalog_start)

    def test_scope_stale_and_race(self):
        with TemporaryDirectory() as tmp:
            with Package.create(Path(tmp)/'compact') as p:
                with self.assertRaisesRegex(ValueError, 'aligned'):
                    estimate(p, seed(p))
            path = Path(tmp)/'volume'
            with Package.create(path, alignment=4096) as p:
                pin = seed(p)
                with self.assertRaisesRegex(ValueError, 'revision mismatch'):
                    estimate(p, replace(pin, revision='0'*64))
                with self.assertRaisesRegex(ValueError, 'aligned'), p.workspace(expected=p.head):
                    estimate(p, pin)
                with patch.object(p.volume, 'provider', object()), self.assertRaisesRegex(ValueError, 'aligned'):
                    estimate(p, pin)
                fetch = p.block
                def race(key):
                    if p.volume.latest()[0] == p.volume.serial:
                        with Package.open(path, writable=True) as other:
                            seed(other, b'new')
                    return fetch(key)
                with patch.object(p, 'block', race), self.assertRaisesRegex(ValueError, 'stale volume'):
                    estimate(p, pin)
            with Package.open(path) as p:
                with self.assertRaisesRegex(ValueError, 'stale generation'):
                    estimate(p, pin)
