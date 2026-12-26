# SPDX-License-Identifier: MIT
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_batch_relayout as batch
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from ozma_sdk.ozmapack_disk import Volume
from ozma_sdk.ozmapack_relayout_estimate import estimate_relayout
from test_ozmapack_layouts import MemoryPack


LIMITS = dict(max_bytes=128*1024**2, max_blocks=32768, max_operations=262144, max_new_bytes=128*1024**2)


def setup(p):
    with p.workspace(expected=p.head) as w:
        revs = [w.put('file', b'x'*131072+b'end', rep=rep) for rep in ('a', 'b')]
    return [(Pin(p.head, 'file', rep, rev), 'paged') for rep, rev in zip(('a', 'b'), revs)]


def estimate(p, requests, **limits):
    return batch.estimate_batch_relayout(p, p.id, requests, expected_head=p.head, **(LIMITS | limits))


class BatchTests(unittest.TestCase):
    def test_shared_aliases_order_exact_limits_and_history(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'fixture'
                with Package.create(path, alignment=alignment) as p:
                    requests = setup(p)
                before = sha256(path.read_bytes()).digest()
                with Package.open(path) as p:
                    sql = []
                    p.db.set_trace_callback(sql.append)
                    with patch.object(p, 'workspace', self.fail), patch.object(Volume, 'write', self.fail):
                        cost = estimate(p, requests)
                    self.assertTrue(sql and all(s.startswith(('SELECT ', 'PRAGMA data_version')) for s in sql))
                    self.assertFalse(p.db.in_transaction or p.db.total_changes)
                    first, second = cost.items
                    self.assertGreater(first.estimate.emissions, first.estimate.output_blocks)
                    self.assertEqual(cost.output_blocks, first.estimate.output_blocks)
                    self.assertEqual(first.added_bytes, second.earlier_bytes)
                    self.assertEqual(first.added_blocks, second.earlier_blocks)
                    self.assertEqual(second.added_bytes, 0)
                    self.assertGreater(second.stored_bytes, 0)
                    self.assertEqual(cost.new_bytes, first.added_bytes)
                    self.assertEqual(estimate(p, requests[::-1]).new_bytes, cost.new_bytes)
                    for (pin, layout), row in zip(requests, cost.items):
                        self.assertEqual(row.estimate, estimate_relayout(p, p.id, pin, layout=layout,
                            max_bytes=cost.logical_bytes, max_blocks=cost.output_blocks, max_operations=cost.operations))
                    exact = dict(max_bytes=cost.logical_bytes, max_blocks=cost.output_blocks,
                                 max_operations=cost.operations, max_new_bytes=cost.new_bytes)
                    self.assertEqual(estimate(p, requests, **exact), cost)
                    for name, n in exact.items():
                        with self.assertRaisesRegex(ValueError, 'limit'):
                            estimate(p, requests, **(exact | {name:n-1}))
                self.assertEqual(before, sha256(path.read_bytes()).digest())
                with Package.open(path, writable=True) as p:
                    old = [pin for pin, _ in requests]
                    with p.workspace(expected=cost.catalog_head) as w:
                        revs = [w.relayout(pin.resource, rep=pin.representation, expected=pin.revision,
                                           layout=layout, max_bytes=cost.logical_bytes) for pin, layout in requests]
                    new = [replace(pin, generation=p.head, revision=r) for pin, r in zip(old, revs)]
                    actual = dependencies(p, new).blocks
                    additions = actual.keys() - dependencies(p, old).blocks.keys()
                    self.assertEqual(sum(actual[k].block_bytes for k in additions), cost.new_bytes)
                    self.assertEqual(sum(b.block_bytes for b in actual.values()), cost.output_bytes)
                    back = estimate(p, [(new[0], 'paged'), (new[1], 'stream')], max_new_bytes=0)
                    self.assertEqual([r.estimate.unchanged for r in back.items], [True, False])
                    self.assertEqual(back.conversion_bytes, 131075)
                    self.assertTrue(all(r.stored_bytes == r.estimate.output_bytes for r in back.items))
                    with self.assertRaisesRegex(ValueError, 'stale pin'):
                        estimate(p, requests)

    def test_preflight(self):
        with MemoryPack() as p:
            req = setup(p)
            a, b = req
            with patch.object(p, 'block', side_effect=AssertionError('early block read')):
                for bad in ([], [a]*129, [a, (a[0], 'stream')], [a, (b[0], 'auto')],
                            [a, (replace(b[0], revision='0'*64), 'stream')], [a, b[0]]):
                    with self.assertRaises(ValueError):
                        estimate(p, bad)
                for key, cap in LIMITS.items():
                    for bad in (False, -1, cap+1, 1.0):
                        with self.assertRaisesRegex(ValueError, 'invalid batch limit'):
                            estimate(p, req, **{key:bad})
                with self.assertRaisesRegex(ValueError, 'logical byte limit'):
                    estimate(p, req, max_bytes=262149)
                with patch.object(p, 'blocks', self.fail), self.assertRaisesRegex(ValueError, 'committed local'):
                    estimate(p, req)
                with self.assertRaisesRegex(ValueError, 'committed local'), p.workspace(expected=p.head):
                    estimate(p, req)

    def test_between_items_and_last_item_drift(self):
        for mode in ('compact', 'aligned', 'same-head'):
            with self.subTest(mode=mode), TemporaryDirectory() as tmp:
                path = Path(tmp)/'fixture'
                with Package.create(path, alignment=4096 if mode=='aligned' else None) as p:
                    req = setup(p)
                    original = batch._estimate
                    def race(*args):
                        e = original(*args)
                        if e.pin.representation == ('b' if mode=='same-head' else 'a'):
                            if mode=='same-head':
                                db = sqlite3.connect(path, isolation_level=None)
                                try:
                                    db.execute('UPDATE package SET id=?', ('changed',))
                                    db.execute('UPDATE package SET id=?', (p.id,))
                                finally:
                                    db.close()
                            else:
                                with Package.open(path, writable=True) as other:
                                    with other.workspace(expected=other.head) as w:
                                        w.put('other', b'change')
                        return e
                    with patch.object(batch, '_estimate', race), self.assertRaisesRegex(ValueError, 'stale|changed'):
                        estimate(p, req)
