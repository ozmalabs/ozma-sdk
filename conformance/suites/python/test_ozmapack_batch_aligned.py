# SPDX-License-Identifier: MIT
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_batch_relayout as batch
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_disk import Volume
from test_ozmapack_batch_relayout import setup, LIMITS


def estimate(p, req, **changes):
    return batch.estimate_aligned_batch_relayout(p, p.id, req, expected_head=p.head, **(LIMITS | changes))


class AlignedBatchTests(unittest.TestCase):
    def test_one_pass_bounds_no_writes(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'volume'
            with Package.create(path, alignment=65536) as p:
                requests = setup(p)
            before = sha256(path.read_bytes()).digest()
            with Package.open(path) as p:
                sql = []
                p.db.set_trace_callback(sql.append)
                with patch.object(Volume, 'begin', self.fail), patch.object(Volume, 'write', self.fail), \
                        patch.object(Volume, 'publish', self.fail), patch.object(p, 'workspace', self.fail), \
                        patch.object(batch, '_estimate', wraps=batch._estimate) as builds:
                    f = estimate(p, requests)
                    self.assertEqual(builds.call_count, len(requests))
                self.assertTrue(sql and all(x.startswith(('SELECT ', 'PRAGMA data_version')) for x in sql))
                self.assertFalse(p.db.in_transaction or p.db.total_changes)
                b = f.batch
                self.assertEqual(b, batch.estimate_batch_relayout(p, p.id, requests, expected_head=p.head, **LIMITS))
                self.assertEqual(len(f.placements), b.new_blocks)
                self.assertTrue(all(x.item_index == 0 for x in f.placements))
                self.assertEqual(b.items[1].earlier_bytes, b.new_bytes)
                self.assertEqual(sum(x.gap for x in f.placements), f.block_gaps)
                exact = dict(max_bytes=b.logical_bytes, max_operations=b.operations,
                             max_blocks=b.output_blocks, max_new_bytes=b.new_bytes)
                self.assertEqual(f, estimate(p, requests, **exact))
                for name, n in exact.items():
                    with self.assertRaisesRegex(ValueError, 'limit'):
                        estimate(p, requests, **(exact | {name:n-1}))
                with self.assertRaisesRegex(ValueError, 'duplicate binding'):
                    estimate(p, requests*2)
                with self.assertRaisesRegex(ValueError, 'revision mismatch'):
                    estimate(p, [(replace(requests[0][0], revision='0'*64), 'paged')])
            self.assertEqual(sha256(path.read_bytes()).digest(), before)

    def test_rollback_suffix_unchanged_and_reuse(self):
        with TemporaryDirectory() as tmp:
            with Package.create(Path(tmp)/'volume', alignment=65536) as p:
                requests = setup(p)
                original = estimate(p, requests)
                with self.assertRaisesRegex(ValueError, 'logical byte limit exceeded'), p.workspace(expected=p.head) as w:
                    for i, (pin, mode) in enumerate(requests):
                        w.relayout(pin.resource, rep=pin.representation, expected=pin.revision,
                                   layout=mode, max_bytes=131075-i)
                self.assertGreater(p.volume.cursor, p.volume.end)
                self.assertEqual(estimate(p, requests), original)
                with p.workspace(expected=p.head) as w:
                    revs = [w.relayout(pin.resource, rep=pin.representation, expected=pin.revision,
                                       layout=mode, max_bytes=131075) for pin, mode in requests]
                self.assertEqual(p.volume.start, original.catalog_start)
                pins = [Pin(p.head, 'file', rep, rev) for rep, rev in zip(('a', 'b'), revs)]
                same = estimate(p, [(pin, 'paged') for pin in pins], max_new_bytes=0)
                self.assertIsNone(same.catalog_start)
                self.assertEqual((same.block_end, same.catalog_padding), (p.volume.end, 0))
                back = estimate(p, [(pin, 'stream') for pin in pins], max_new_bytes=0)
                self.assertEqual((back.block_end, back.block_gaps, back.placements), (p.volume.end, 0, ()))
                with p.workspace(expected=p.head) as w:
                    for pin in pins:
                        w.relayout('file', rep=pin.representation, expected=pin.revision, layout='stream',
                                   max_bytes=131075)
                self.assertEqual(p.volume.start, back.catalog_start)
                self.assertEqual(back.catalog_start, back.block_end+back.catalog_padding)

    def test_scope_and_intervening_publication(self):
        with TemporaryDirectory() as tmp:
            with Package.create(Path(tmp)/'compact') as p:
                with self.assertRaisesRegex(ValueError, 'aligned'):
                    estimate(p, setup(p))
            path = Path(tmp)/'aligned'
            with Package.create(path, alignment=4096) as p:
                requests = setup(p)
                with patch.object(p.volume, 'provider', object()), self.assertRaisesRegex(ValueError, 'aligned'):
                    estimate(p, requests)
                with self.assertRaisesRegex(ValueError, 'aligned'), p.workspace(expected=p.head):
                    estimate(p, requests)
                original = batch._batch
                def race(*args):
                    result = original(*args)
                    with Package.open(path, writable=True) as other:
                        with other.workspace(expected=other.head) as w:
                            w.put('elsewhere', b'new')
                    return result
                with patch.object(batch, '_batch', race), self.assertRaisesRegex(ValueError, 'stale volume'):
                    estimate(p, requests)
                with self.assertRaisesRegex(ValueError, 'stale volume'):
                    estimate(p, requests)
            with Package.open(path) as p:
                with self.assertRaisesRegex(ValueError, 'stale pin'):
                    estimate(p, requests)
