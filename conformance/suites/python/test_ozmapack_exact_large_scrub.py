# SPDX-License-Identifier: MIT
import unittest
from dataclasses import replace
from unittest.mock import patch

from ozma_sdk import ozmapack_plan_scrub as scrub
from ozma_sdk.ozmapack import CHUNK, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup
from test_ozmapack_layouts import MemoryPack


class ExactScrub(unittest.TestCase):
    def setUp(self):
        p = self.p = self.enterContext(MemoryPack())
        with p.workspace(expected=p.head) as w:
            rev = w.put('x',b'odd')
        self.pin = Pin(p.head,'x','native',rev)
        self.key = _leaf(b'odd')
        plan = LeafPlan(3,('copy',),(XorGroup('g',('a','b','p')),))
        self.entries = [(self.key,plan)]*8193
        self.rows = {l:PieceReadback(self.key,l,'try-'+l,b)
                     for l,b in prepare_leaf(self.key,b'odd',plan=plan).items()}
        self.calls = []
        self.opts = dict(scope='test',stages={l:r.stage for l,r in self.rows.items()},
                         authorize=lambda k:k == self.key,original=self.original,
                         authorize_target=lambda k,l,s:k == self.key and s == 'try-'+l,
                         readback=self.readback,max_reads=5,max_bytes=12,max_blocks=1,
                         max_edges=0,max_memberships=2,max_entries=8193,max_locations=4,max_piece_bytes=9)
        p.db.execute('PRAGMA query_only=ON')

    def original(self,key,n):
        self.calls.append(('source',n))
        return b'odd'

    def readback(self,l,n):
        self.calls.append((l,n))
        if l not in self.rows:
            raise Unavailable()
        return self.rows[l]

    def check(self,**changes):
        entries = changes.pop('entries',self.entries)
        return scrub.scrub_exact_plans_large(self.p,self.p.id,[self.pin]*2,entries,**(self.opts | changes))

    def test_deduplicated_fresh_parity(self):
        with patch.object(scrub,'exact_plan_coverage_large',wraps=scrub.exact_plan_coverage_large) as exact:
            r = self.check()
        self.assertEqual(exact.call_count,1)
        self.assertTrue(r.all_matched)
        self.assertEqual(r.coverage.plan_entries[self.key],tuple(range(8193)))
        self.rows['p'] = replace(self.rows['p'],stage='prior')
        stale = self.check()
        self.assertEqual(stale.unconfirmed,('p',))
        self.assertEqual(stale.leaves[self.key].checks[-1].outcome,'wrong_identity')
        del self.rows['p']
        absent = self.check()
        self.assertEqual(absent.leaves[self.key].checks[-1].outcome,'target_unavailable')
        self.assertEqual(self.calls,[('source',3),('copy',3),('a',2),('b',2),('p',2)]*3)
        self.assertEqual((absent.original_bytes,absent.target_bytes,absent.unchecked),(3,9,()))
        self.assertFalse(absent.all_matched)

    def test_incomplete_and_missing_stage(self):
        for kw,reason in ((dict(max_reads=4),'reads'),(dict(max_bytes=11),'bytes'),
                          (dict(stages={k:'try-'+k for k in ('copy','a','b')}),None)):
            self.calls.clear()
            r = self.check(**kw)
            self.assertEqual((r.partial,r.all_matched,r.unchecked,r.limit_hit),(True,False,('p',),reason))
            self.assertEqual((r.original_reads,r.target_reads,r.target_bytes),(1,3,7))
            self.assertNotIn(('p',2),self.calls)
        self.calls.clear()
        r = self.check(max_reads=1)
        self.assertFalse(r.partial or r.all_matched or self.calls)
        self.assertEqual(r.unchecked,('copy','a','b','p'))

    def test_grants_and_errors(self):
        with self.assertRaises(PermissionError):
            self.check(authorize=lambda k:False)
        self.assertFalse(self.calls)
        with self.assertRaises(PermissionError):
            self.check(authorize_target=lambda k,l,s:l != 'p')
        self.assertEqual(self.calls[-1],('b',2))
        with self.assertRaises(PermissionError):
            self.check(authorize_target=lambda k,l,s:('p',2) not in self.calls)
        self.assertEqual(self.calls[-1],('p',2))
        def fail(*args):
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            self.check(readback=fail)

    def test_same_evidence_as_legacy_scrub(self):
        opts = {k:v for k,v in self.opts.items() if k not in ('max_entries','max_locations','max_piece_bytes')}
        for changes in ({},dict(max_reads=4),dict(max_bytes=11),dict(stages={'p':'try-p'})):
            self.calls.clear()
            old = scrub.scrub_plans_large(self.p,self.p.id,[self.pin]*2,self.entries[:1],**(opts | changes))
            calls = self.calls.copy()
            self.calls.clear()
            current = self.check(**changes)
            self.assertEqual(calls,self.calls)
            # Only the indexes of repeated declarations differ.
            normalized = replace(current.coverage,plan_entries=old.coverage.plan_entries)
            self.assertEqual(replace(current,coverage=normalized),old)

    def test_preflight_and_legacy_bounds(self):
        for changes in (dict(entries=self.entries[:-1]),dict(entries=self.entries*4),
                        dict(max_entries=8192),dict(max_locations=3),dict(max_piece_bytes=8),
                        dict(max_memberships=1),dict(max_reads=73729),dict(max_bytes=73728*CHUNK+1),
                        dict(max_reads=True),dict(stages={'a':'id','b':'id'}),dict(stages={'other':'id'}),
                        dict(entries=self.entries[:-1]+[(self.key,LeafPlan(3,('other',)))])):
            with self.assertRaises(ValueError):
                self.check(**changes)
        args = self.p,self.p.id,[self.pin]*2,self.entries
        for field in (k for k in self.opts if k.startswith('max_')):
            with self.assertRaises(TypeError):
                scrub.scrub_exact_plans_large(*args,**{k:v for k,v in self.opts.items() if k!=field})
        opts = {k:v for k,v in self.opts.items() if k not in ('max_entries','max_locations','max_piece_bytes')}
        with self.assertRaises(ValueError):
            scrub.scrub_plans_large(*args,**opts)
        self.assertFalse(self.calls)
