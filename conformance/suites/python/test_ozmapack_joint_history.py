# SPDX-License-Identifier: MIT
"""A warm current leaf still requires live access after retained-history accounting."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.ozmapack import Package, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_history_plan_delta import history_plan_delta
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup


class HistoryCost(unittest.TestCase):
    def test_fresh_slots_on_shared_leaf_do_not_grant_cache_access(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'thin'
            store = {}
            with Package.create(Path(folder) / 'source') as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', b'odd')
                old = Pin(p.head, 'x', 'native', rev)
                with p.workspace(expected=p.head) as w:
                    rev = w.patch('x', 0, b'X', expected=rev)
                last = Pin(p.head, 'x', 'native', rev)
                original = (_leaf(b'odd'), LeafPlan(3, ('old',)))
                shared = (original[0], LeafPlan(3, ('old',), (XorGroup('g', ('a','b','c')),)))
                current = (_leaf(b'Xdd'), LeafPlan(3, ('new',)))
                d = history_plan_delta(p, p.id, baseline_pins=[old], current_pins=[old, last],
                                       baseline_entries=[original], union_entries=[shared, current],
                                       scope='trial', max_blocks=2, max_edges=0, max_memberships=3,
                                       max_entries=2, max_locations=5, max_piece_bytes=12, max_staged_bytes=9)
                self.assertEqual((d.shared.staged_bytes, d.total.staged_bytes, d.authority), (6, 9, 'none'))
                p.thin(path, publish=store.__setitem__)
            live = True
            with Package.open(path, blocks=store.__getitem__) as p:
                p.enable_block_cache(max_bytes=3, partitions={'hot': 3},
                                     claims=[(original[0], None), (current[0], 'hot')],
                                     authorize=lambda k: live and k in store, admit=lambda *_: True)
                self.assertEqual(p.resolve('x', at=old.generation).read(0, 3), b'odd')
                self.assertEqual(p.block_cache_info()['resident_bytes'], 0)
                r = p.resolve('x')
                for _ in range(2):
                    self.assertEqual(r.read(0, 3), b'Xdd')
                self.assertEqual(p.block_cache_info()['hits'], 1)
                live = False
                with self.assertRaises(PermissionError):
                    r.read(0, 3)
                self.assertEqual(p.block_cache_info()['hits'], 1)
