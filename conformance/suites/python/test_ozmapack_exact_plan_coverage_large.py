# SPDX-License-Identifier: MIT
import unittest
from dataclasses import replace
from unittest.mock import patch

from ozma_sdk import ozmapack_plan_coverage as coverage
from ozma_sdk.ozmapack import CHUNK, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_plan_set import validate_plan_set
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup
from test_ozmapack_layouts import MemoryPack


class ExactLarge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = cls.p = MemoryPack()
        cls.addClassCleanup(p.close)
        cls.pins, cls.entries = [], []
        for start in (0,4096,8192):
            with p.workspace(expected=p.head) as w:
                leaves = []
                for i in range(start,min(start+4096,8193)):
                    raw = i.to_bytes(3,'big')
                    leaves.append(w._store(raw))
                    cls.entries.append((_leaf(raw),LeafPlan(3,(str(i),))))
                if len(leaves) == 1:
                    rev = w.put('x',raw)
                else:
                    tree = w._store(None,[w._store(None,leaves[j:j+64]) for j in range(0,4096,64)])
                    rev = w._revision('x','native','bytes','{}',(*tree,2))
            cls.pins.append(Pin(p.head,'x','native',rev))
        p.db.execute('PRAGMA query_only=ON')
        cls.opts = dict(scope='one',max_blocks=8323,max_edges=8320,max_memberships=8323,
                        max_entries=8193,max_locations=8193,max_piece_bytes=24579)

    def check(self,entries,**changes):
        return coverage.exact_plan_coverage_large(self.p,self.p.id,self.pins,entries,**(self.opts | changes))

    def test_exact_and_one_short(self):
        with patch.object(coverage,'dependencies_large',wraps=coverage.dependencies_large) as walk:
            result = self.check(self.entries)
        self.assertTrue(result.exact)
        self.assertEqual((len(result.leaves),len(result.branches),walk.call_count),(8193,130,1))
        for field in self.opts.keys()-{'scope'}:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.check(self.entries,**{field:self.opts[field]-1})

    def test_repeated_indexes_and_incomplete_coverage(self):
        repeated = self.entries+self.entries[:1]
        with self.assertRaisesRegex(ValueError,'entry count'):
            self.check(repeated)
        view = self.check(repeated,max_entries=8194)
        self.assertEqual(view.plan_entries[self.entries[0][0]],(0,8193))
        key,plan = self.entries[-1]
        for tail in ([],self.entries[:1],[(_leaf(b'extra'),plan)],[(key,replace(plan,length=2))]):
            with self.assertRaisesRegex(ValueError,'exact plan coverage'):
                self.check(self.entries[:-1]+tail)
        with self.assertRaisesRegex(ValueError,'exact plan coverage'):
            self.check(self.entries+[(_leaf(b'extra'),LeafPlan(5,('extra',)))],
                       max_entries=8194,max_locations=8194,max_piece_bytes=24584)
        with self.assertRaises(ValueError):
            self.check([])

    def test_old_limits_and_whole_selection_collisions(self):
        rows = self.entries
        with patch.object(coverage,'dependencies_large',side_effect=AssertionError('early traversal')):
            with self.assertRaises(ValueError):
                validate_plan_set(rows,scope='one',max_entries=8193)
            with self.assertRaisesRegex(ValueError,'entry count'):
                coverage.plan_coverage_large(self.p,self.p.id,self.pins,rows,scope='one',
                    max_blocks=8323,max_edges=8320,max_memberships=8323)
            with self.assertRaisesRegex(ValueError,'entry count'):
                coverage.plan_coverage(self.p,self.p.id,self.pins,rows,scope='one')
            for key,plan,reason in ((rows[0][0],rows[-1][1],'conflicting shared'),
                                    (rows[-1][0],rows[0][1],'reused piece'),
                                    (rows[-1][0],LeafPlan(3,tuple(map(str,range(33)))),'oversized')):
                with self.assertRaisesRegex(ValueError,reason):
                    self.check(rows[:-1]+[(key,plan)])
            def coded(i):
                return rows[i][0],LeafPlan(3,groups=(XorGroup('same',tuple(str(i)+s for s in 'abp')),))
            with self.assertRaisesRegex(ValueError,'reused coding group'):
                self.check([coded(0)]+rows[1:-1]+[coded(-1)],max_locations=8200,max_piece_bytes=24600)

    def test_explicit_limit_validation(self):
        for field,cap in dict(max_entries=32768,max_locations=65536,max_piece_bytes=65536*CHUNK,
                              max_blocks=32768,max_edges=262144,max_memberships=262144).items():
            for value in (True,-1,cap+1):
                with self.subTest(field=field,value=value), self.assertRaises(ValueError):
                    self.check(self.entries,**{field:value})
            with self.assertRaises(TypeError):
                coverage.exact_plan_coverage_large(self.p,self.p.id,self.pins,self.entries,
                    **{k:v for k,v in self.opts.items() if k!=field})
