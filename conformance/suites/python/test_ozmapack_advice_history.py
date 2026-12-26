# SPDX-License-Identifier: MIT
"""An exact endpoint inventory can hide a pre-edit obligation on the same digest."""

import unittest

from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_history_accounting import account_history
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup
from test_ozmapack_layouts import MemoryPack


class WorkingHistory(unittest.TestCase):
    def test_exact_endpoints_omit_working_role_without_missing_digests(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'abc')
            old = Pin(p.head, 'x', 'native', rev)
            with p.workspace(expected=p.head) as w:
                new = w.patch('x', 0, b'X', expected=rev)
            final = Pin(p.head, 'x', 'native', new)
            archive = (_leaf(b'abc'), LeafPlan(3, ('copy',)))
            working = (_leaf(b'Xbc'), LeafPlan(3, groups=(XorGroup('g', ('a', 'b', 'c')),)))
            both = (archive[0], LeafPlan(3, ('copy',), (XorGroup('old', ('d', 'e', 'f')),)))
            opts = dict(scope='one', baseline_pins=[old], max_blocks=2, max_edges=0,
                        max_memberships=3, max_entries=2, max_locations=7, max_piece_bytes=15)
            ends = account_history(p, p.id, current_pins=[final], entries=[archive, working], **opts)
            full = account_history(p, p.id, current_pins=[old, final], entries=[both, working], **opts)
            self.assertTrue(ends.coverage.exact and full.coverage.exact)
            self.assertEqual(ends.coverage.leaves.keys(), full.coverage.leaves.keys())
            self.assertNotEqual(ends.coverage.pins, full.coverage.pins)
            self.assertEqual((ends.union.piece_bytes, full.union.piece_bytes), (9, 15))
            self.assertEqual(full.added_only.piece_bytes, ends.added_only.piece_bytes)
            self.assertEqual(full.shared.piece_bytes, 9)
            self.assertEqual(full.authority, 'none')
