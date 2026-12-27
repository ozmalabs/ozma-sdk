# SPDX-License-Identifier: MIT
import unittest
from unittest.mock import patch

from ozma_sdk import ozmapack_plan_coverage as coverage
from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_attempt_staging import estimate_attempt_staging, estimate_attempt_staging_maximum
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup
from test_ozmapack_layouts import MemoryPack


class MaximumStaging(unittest.TestCase):
    def setUp(self):
        self.p = p = self.enterContext(MemoryPack())
        with p.workspace(expected=p.head) as w:
            odd = w.put('odd',b'abc')
            empty = w.put('zero',b'')
        pins = [Pin(p.head,'odd','native',odd),Pin(p.head,'zero','native',empty)]
        group = XorGroup('g',('a','b','p'))
        zero = (_leaf(b''),LeafPlan(0,('z',)))
        before = [(_leaf(b'abc'),LeafPlan(3,('r','drop','old'),(group,))),zero]
        after = [(_leaf(b'abc'),LeafPlan(3,('r','fresh'),(group,))),zero]
        self.opts = dict(scope='one',baseline_pins=pins,current_pins=pins[:1],
                         baseline_entries=before,union_entries=after+[zero]*8191,
                         baseline_attempts=[(l,'id-'+l) for l in ('r','drop','old','a','b','p','z')],
                         union_attempts=[(l,('new-' if l in 'bpz' else 'id-')+l) for l in ('r','fresh','a','b','p','z')],
                         max_blocks=2,max_edges=0,max_memberships=3,max_baseline_entries=2,
                         max_baseline_locations=7,max_baseline_piece_bytes=15,max_union_entries=8193,
                         max_union_locations=6,max_union_piece_bytes=12,max_staged_locations=4,max_staged_bytes=7)
        p.db.execute('PRAGMA query_only=ON')

    def estimate(self,**changes):
        return estimate_attempt_staging_maximum(self.p,self.p.id,**(self.opts | changes))

    def test_gross_staging_and_fresh_recovery(self):
        from ozma_sdk.ozmapack_readback import PieceReadback
        from ozma_sdk.ozmapack_reader import Unavailable
        from ozma_sdk.ozmapack_recovery_accounting import account_recovery_maximum

        opts = self.opts
        delta = self.estimate()
        predicted = set(delta.delta.fresh).union(delta.rotated)
        stored = dict(opts['baseline_attempts'])
        wanted = dict(opts['union_attempts'])
        payload = dict(r=b'abc',fresh=b'abc',a=b'ab',b=b'c\0',p=b'\x02b',z=b'')

        def read(loc,n):
            if loc not in stored:
                raise Unavailable()
            key = _leaf(b'' if loc == 'z' else b'abc')
            return PieceReadback(key,loc,stored[loc],payload[loc])

        def observe():
            r = account_recovery_maximum(self.p,self.p.id,opts['baseline_pins']+opts['current_pins'],
                opts['union_entries'],expected_head=self.p.head,scope=opts['scope'],attempts=opts['union_attempts'],
                authorize=lambda k:k in (_leaf(b''),_leaf(b'abc')),original=lambda k,n:b'abc' if n else b'',
                authorize_target=lambda k,l,s:wanted[l] == s,readback=read,max_reads=8,max_bytes=15,
                max_blocks=2,max_edges=0,max_memberships=3,max_entries=8193,max_locations=6,max_piece_bytes=12)
            self.assertTrue(r.complete)
            self.assertEqual(r.authority,'none')
            return r,{t.location for t in r.targets if t.outcome != 'matched'}

        r,gaps = observe()
        self.assertEqual((gaps,r.outstanding_bytes),(predicted,delta.staged_bytes))
        stored.update({l:wanted[l] for l in predicted if l != 'z'})
        r,gaps = observe()
        self.assertEqual((gaps,r.outstanding_bytes,r.all_matched),({'z'},0,False))
        stored['z'] = wanted['z']
        self.assertTrue(observe()[0].all_matched)
        stored['fresh'] = 'stale'
        prior,prior_gaps = observe()
        self.assertEqual(prior_gaps,{'fresh'})
        stored['fresh'] = wanted['fresh']
        stored['r'] = 'stale'
        r,gaps = observe()
        self.assertEqual((r.unconfirmed_count,r.outstanding_bytes),(prior.unconfirmed_count,prior.outstanding_bytes))
        self.assertEqual(gaps,{'r'})
        self.assertTrue(gaps.isdisjoint(predicted))

    def test_rotations_and_negative_net(self):
        with patch.object(coverage,'dependencies_large',wraps=coverage.dependencies_large) as walk:
            r = self.estimate()
        self.assertEqual(walk.call_count,1)
        self.assertEqual((r.rotated,r.rotated_locations,r.rotated_bytes),(('b','p','z'),3,4))
        self.assertEqual((r.staged_locations,r.staged_bytes,r.authority),(4,7,'none'))
        self.assertEqual((r.delta.total.net_bytes,r.delta.total.staged_bytes),(-3,3))
        self.assertEqual(set(r.delta.source_only),{'drop','old'})
        self.assertEqual(set(r.delta.fresh),{'fresh'})
        self.assertEqual(len(r.delta.history.coverage.plan_entries[_leaf(b'')]),8192)

    def test_mandatory_independent_budgets(self):
        for field,value in self.opts.items():
            if not field.startswith('max_'):
                continue
            with self.assertRaises(TypeError):
                estimate_attempt_staging_maximum(self.p,self.p.id,**{k:v for k,v in self.opts.items() if k!=field})
            for bad in (value-1,True):
                with self.subTest(field=field,bad=bad),self.assertRaises(ValueError):
                    self.estimate(**{field:bad})
        for field in ('max_baseline_locations','max_union_locations','max_staged_locations'):
            with self.assertRaises(ValueError):
                self.estimate(**{field:65537})

    def test_exact_attempt_namespace(self):
        for field in ('baseline_attempts','union_attempts'):
            pairs = self.opts[field]
            for bad in (dict(pairs),pairs[:-1],pairs[:-1]+pairs[:1],pairs[:-1]+[('z',' ')],
                        pairs[:-1]+[('z','id-a')],pairs[:-1]+[('unused','unique')]):
                with self.assertRaises(ValueError):
                    self.estimate(**{field:bad})
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            self.estimate(union_attempts=self.opts['union_attempts'][:-1]+[('z','id-drop')])
        with self.assertRaisesRegex(ValueError,'inexact attempt'):
            self.estimate(baseline_attempts=self.opts['baseline_attempts'][0:1]+self.opts['baseline_attempts'][2:])

    def test_legacy_cap_and_small_equivalence(self):
        old = {k:v for k,v in self.opts.items() if not k.startswith(('max_baseline_','max_union_'))}
        old.update(max_entries=8192,max_locations=7,max_piece_bytes=15)
        with self.assertRaises(ValueError):
            estimate_attempt_staging(self.p,self.p.id,**old)
        old['union_entries'] = old['union_entries'][:2]
        self.assertEqual(estimate_attempt_staging(self.p,self.p.id,**old),
                         self.estimate(union_entries=old['union_entries']))

    def test_empty_rotation_alone(self):
        ids = self.opts['baseline_attempts'][:-1]+[('z','next')]
        changes = dict(union_entries=self.opts['baseline_entries'],union_attempts=ids,
                       max_union_locations=7,max_union_piece_bytes=15,max_staged_bytes=0)
        r = self.estimate(**changes,max_staged_locations=1)
        self.assertEqual((r.staged_locations,r.staged_bytes,r.rotated),(1,0,('z',)))
        with self.assertRaisesRegex(ValueError,'staged location'):
            self.estimate(**changes,max_staged_locations=0)
