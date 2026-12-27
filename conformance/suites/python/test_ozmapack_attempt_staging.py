# SPDX-License-Identifier: MIT
import unittest
from unittest.mock import patch

from ozma_sdk import ozmapack_plan_coverage as coverage
from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_attempt_staging import estimate_attempt_staging
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup
from test_ozmapack_layouts import MemoryPack


class Staging(unittest.TestCase):
    def setUp(self):
        p = self.p = MemoryPack()
        self.addCleanup(p.close)
        with p.workspace(expected=p.head) as w:
            a = w.put('odd', b'abc')
            b = w.put('empty', b'')
        pins = [Pin(p.head,'odd','native',a), Pin(p.head,'empty','native',b)]
        p.db.execute('PRAGMA query_only=ON')
        group = XorGroup('g',('l','r','p'))
        self.entries = [(_leaf(b'abc'),LeafPlan(3,('copy',),(group,))),
                        (_leaf(b''),LeafPlan(0,('zero',)))]
        self.ids = [(l,'id-'+l) for l in ('copy','l','r','p','zero')]
        self.opts = dict(scope='trial',baseline_pins=pins,current_pins=pins,
                         baseline_entries=self.entries*2,union_entries=self.entries,
                         baseline_attempts=self.ids,union_attempts=self.ids[::-1],
                         max_blocks=2,max_edges=0,max_memberships=4,max_entries=4,
                         max_locations=6,max_piece_bytes=9,max_staged_locations=0,max_staged_bytes=0)

    def estimate(self,**changes):
        return estimate_attempt_staging(self.p,self.p.id,**(self.opts | changes))

    def test_same_plan_repeated_references_and_rotated_padded_data(self):
        same = self.estimate()
        self.assertEqual((same.staged_locations,same.staged_bytes,same.rotated),(0,0,()))
        changed = [(loc,'next-'+loc if loc in ('r','copy') else stage) for loc,stage in self.ids]
        opts = dict(union_attempts=changed,max_staged_locations=2,max_staged_bytes=5)
        with patch.object(coverage,'dependencies_large',wraps=coverage.dependencies_large) as walk:
            result = self.estimate(**opts)
        self.assertEqual(walk.call_count,1)
        self.assertEqual(result.delta.total.staged_bytes,0)
        self.assertEqual((result.rotated,result.rotated_bytes,result.authority),(('copy','r'),5,'none'))
        self.assertEqual(result.rotated_locations,2)
        self.assertEqual((result.staged_locations,result.staged_bytes),(2,5))
        for field in ('max_staged_locations','max_staged_bytes'):
            with self.assertRaises(ValueError):
                self.estimate(**(opts | {field:opts[field]-1}))

    def test_zero_length_rotation_needs_location(self):
        ids = self.ids[:-1]+[('zero','new')]
        with self.assertRaisesRegex(ValueError,'staged location'):
            self.estimate(union_attempts=ids)
        r = self.estimate(union_attempts=ids,max_staged_locations=1)
        self.assertEqual((r.rotated,r.staged_locations,r.staged_bytes),(('zero',),1,0))

    def test_fresh_plus_rotated_without_credit_for_dropped_group(self):
        opts = dict(union_entries=[(_leaf(b'abc'),LeafPlan(3,('copy','new'))),self.entries[1]],
                    union_attempts=[('copy','next'),('new','fresh'),self.ids[-1]],
                    max_staged_locations=2,max_staged_bytes=6)
        r = self.estimate(**opts)
        self.assertEqual((r.delta.total.net_bytes,r.delta.total.removed_bytes),(-3,6))
        self.assertEqual((r.staged_locations,r.staged_bytes,r.rotated_bytes),(2,6,3))
        self.assertEqual(set(r.delta.source_only),{'l','r','p'})
        for change in (dict(max_staged_bytes=5),dict(max_staged_locations=1),
                       dict(baseline_attempts=[self.ids[0],self.ids[-1]]),
                       dict(union_attempts=[('copy','next'),('new','id-p'),self.ids[-1]])):
            with self.assertRaises(ValueError):
                self.estimate(**(opts | change))

    def test_inexact_or_ambiguous_attempts(self):
        for field in ('baseline_attempts','union_attempts'):
            for pairs in ([],dict(self.ids),self.ids[:-1],self.ids+self.ids[:1],
                          self.ids+[('extra','extra')],self.ids[:-1]+[('extra','a')],
                          self.ids[:-1]+[('zero','id-p')],self.ids[:-1]+[('zero',' ')],
                          self.ids[:-1]+[('zero',True)],self.ids[:-1]+[['zero','new']],
                          self.ids[:-1]+[('zero',)],self.ids*2,
                          self.ids[:3]+[('zero','id-p'),('p','id-zero')]):
                with self.subTest(side=field,pairs=pairs), self.assertRaises(ValueError):
                    self.estimate(**{field:pairs})

    def test_limits_and_history_validation(self):
        for field in ('max_locations','max_staged_locations','max_staged_bytes'):
            for value in (True,None,-1,2**32+1):
                with self.assertRaises(ValueError):
                    self.estimate(**{field:value})
        for kw in (dict(max_staged_locations=65537),dict(max_locations=4),dict(max_piece_bytes=8),
                   dict(max_memberships=3),dict(union_entries=self.entries[:1]),
                   dict(union_entries=[(_leaf(b'abc'),LeafPlan(3,('r',))),self.entries[1]])):
            with self.assertRaises(ValueError):
                self.estimate(**kw)
