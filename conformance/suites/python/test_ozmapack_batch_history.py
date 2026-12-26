# SPDX-License-Identifier: MIT
"""Two converted owners share a new coding group and retain an old tail."""
import unittest

from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_batch_relayout import estimate_batch_relayout
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_history_plan_delta import history_plan_delta
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup
from test_ozmapack_layouts import MemoryPack


class BatchHistory(unittest.TestCase):
    def test_new_group_once_and_old_tail_expansion(self):
        with MemoryPack() as p:
            page = b'x' * 4096
            data = page * 16 + b'odd'
            names = ('a', 'b')
            with p.workspace(expected=p.head) as w:
                for name in names:
                    w.put(name, data, layout='stream')

            def pins():
                return [Pin(p.head, name, 'native', p.resolve(name).revision) for name in names]

            old = pins()
            batch = estimate_batch_relayout(p, p.id, [(point, 'paged') for point in old],
                                            expected_head=p.head, max_bytes=2*len(data), max_blocks=32,
                                            max_operations=256, max_new_bytes=16384)
            self.assertEqual(batch.items[1].added_bytes, 0)
            self.assertEqual(batch.items[1].earlier_bytes, batch.new_bytes)
            with p.workspace(expected=batch.catalog_head) as w:
                for point in old:
                    w.relayout(point.resource, layout='paged', expected=point.revision, max_bytes=len(data))
            whole = (_leaf(data[:-3]), LeafPlan(65536, ('copy',)))
            tail = (_leaf(b'odd'), LeafPlan(3, ('tail',)))
            shared = (tail[0], LeafPlan(3, ('tail',), (XorGroup('t', ('l','r','p')),)))
            added = (_leaf(page), LeafPlan(4096, groups=(XorGroup('g', ('a','b','c')),)))
            d = history_plan_delta(p, p.id, baseline_pins=old, current_pins=pins(), scope='batch',
                                   baseline_entries=[whole,tail]*2, union_entries=[whole,shared,added]*2,
                                   max_blocks=32, max_edges=64, max_memberships=64, max_entries=6,
                                   max_locations=8, max_piece_bytes=71689, max_staged_bytes=6150)
            self.assertEqual(d.history.coverage.leaves[tail[0]].references, (0,1,2,3))
            self.assertEqual(d.history.coverage.leaves[added[0]].references, (2,3))
            self.assertEqual((d.shared.staged_bytes, d.added_only.staged_bytes), (6,6144))
            self.assertEqual(d.total.staged_bytes, 6150)
