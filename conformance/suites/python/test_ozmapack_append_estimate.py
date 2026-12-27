# SPDX-License-Identifier: MIT
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK, FANOUT
from ozma_sdk.ozmapack_append_estimate import estimate_append
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import check_layout
from test_ozmapack_layouts import MemoryPack


class AppendEstimates(unittest.TestCase):
    def compare(self, p, pin, layout, data):
        opts = dict(layout=layout, length=len(data))
        calls = []
        read = p._block

        def observe(key, size, height, **kwargs):
            result = read(key, size, height, **kwargs)
            calls.append((height, len(result)))
            return result

        before = (p.head, p.db.total_changes)
        with patch.object(p, '_block', observe):
            plan = estimate_append(p, p.id, pin, max_edges=65536, **opts)
            self.assertEqual(plan.pin, pin)
            self.assertEqual(plan.package_id, p.id)
            self.assertEqual(plan.authority, 'none')
            self.assertEqual((plan.preflight_branches, plan.preflight_slots),
                             (len(calls), sum(n for _, n in calls)))
            self.assertTrue(all(h for h, _ in calls))
            self.assertEqual(estimate_append(p, p.id, pin, max_edges=plan.preflight_slots, **opts), plan)
            if plan.preflight_slots:
                calls.clear()
                with self.assertRaisesRegex(ValueError, 'layout edge limit'):
                    estimate_append(p, p.id, pin, max_edges=plan.preflight_slots-1, **opts)
                self.assertLess(sum(n for _, n in calls), plan.preflight_slots)
            self.assertEqual(before, (p.head, p.db.total_changes))
            calls.clear()
            with p.workspace(expected=pin.generation) as w:
                w.append(pin.resource, data, expected=pin.revision, rep=pin.representation, layout=layout)
            branches = [n for h, n in calls if h]
            leaves = [n for h, n in calls if not h]
            split = plan.writer_inspection_branches
            self.assertEqual(sum(branches[:split]), plan.writer_inspection_slots)
            self.assertEqual(tuple(branches[split:]), plan.writer_tail_slots)
            self.assertEqual(sum(branches), plan.writer_edges)
            self.assertEqual((len(leaves), sum(leaves)), (plan.writer_leaf_reads, plan.writer_leaf_bytes))
        item = p.resolve(pin.resource, pin.representation)
        self.assertEqual(item.size, plan.result_size)
        self.assertEqual(item.read(plan.logical_bytes, len(data)), data)
        self.assertEqual(estimate_append(p, p.id, pin, max_edges=plan.preflight_slots, **opts), plan)
        return plan

    def test_boundaries_and_repeated_source(self):
        for alignment in (None, 4096, 65536):
            with TemporaryDirectory() as tmp, Package.create(Path(tmp)/'p', alignment=alignment) as p:
                for layout in ('stream', 'grouped', 'paged'):
                    for size in (0, 1, 4096, 16384, CHUNK-1, CHUNK, CHUNK+1, CHUNK*FANOUT,
                                 (1 << 40)-1, 1 << 40, (1 << 63)-2):
                        key = layout+str(size)
                        with p.workspace(expected=p.head) as w:
                            rev = w.put(key, b'', rep='alt')
                        if size:
                            with p.workspace(expected=p.head) as w:
                                rev = getattr(w, layout+'_truncate')(key, size, expected=rev, rep='alt',
                                                                     max_nodes=1, max_edges=0)
                        plan = self.compare(p, Pin(p.head, key, 'alt', rev), layout, b'!')
                        if size == 1 << 40:
                            self.assertEqual(plan.writer_edges, 262 if layout == 'grouped' else 0)
                        if size == 0:
                            self.assertEqual((plan.writer_leaf_reads, plan.writer_leaf_bytes), (1, 0))
                p.verify(expected=p.head)

    def test_legacy_completed_subtrees(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                full = w._store(None, [w._store(bytes(CHUNK//2))]*2)
                last = w._store(None, [w._store(b't')])
                for name, pair, h in [('full', full, 1), ('left', w._store(None, [full, last]), 2),
                                      ('bad', w._store(None, [last, full]), 2),
                                      ('wrapped', w._store(None, [full]), 2)]:
                    w._revision(name, 'native', 'bytes', '{}', (*pair, h))
            p.verify(expected=p.head)
            for key in ('full', 'left', 'bad', 'wrapped'):
                pin = Pin(p.head, key, 'native', p.resolve(key).revision)
                self.assertEqual(check_layout(p, p.id, pin).compatible, ())
                if key in ('full', 'left'):
                    plan = self.compare(p, pin, 'paged', b'!')
                    self.assertEqual(plan.writer_edges, 0 if key == 'full' else 3)
                else:
                    layout = 'paged' if key == 'bad' else 'grouped'
                    with self.assertRaisesRegex(ValueError, 'tree does not match append layout'):
                        estimate_append(p, p.id, pin, layout=layout, length=1, max_edges=100)
                    with self.assertRaisesRegex(ValueError, 'tree does not match append layout'), p.workspace(expected=p.head) as w:
                        w.append(key, b'!', expected=pin.revision, layout=layout)

    def test_identity_limits_and_read_only(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'abc')
            pin = Pin(p.head, 'x', 'native', rev)
            opts = dict(layout='stream', length=8 << 20, max_edges=0)
            p.db.execute('PRAGMA query_only=ON')
            plan = estimate_append(p, p.id, pin, **opts)
            self.assertEqual(plan.writer_leaf_bytes, 3)
            with self.assertRaises(FrozenInstanceError):
                plan.authority = 'write'
            for changes in (dict(length=True), dict(length=0), dict(length=(8 << 20)+1),
                            dict(max_edges=False), dict(max_edges=-1), dict(max_edges=65537), dict(layout='other')):
                with self.assertRaises(ValueError):
                    estimate_append(p, p.id, pin, **(opts | changes))
            with self.assertRaisesRegex(ValueError, 'revision mismatch'):
                estimate_append(p, p.id, replace(pin, revision='0'*64), **opts)
            with self.assertRaisesRegex(ValueError, 'wrong package'):
                estimate_append(p, 'wrong', pin, **opts)
            p.blocks = lambda key: self.fail('external read')
            with self.assertRaisesRegex(ValueError, 'committed local'):
                estimate_append(p, p.id, pin, **opts)
