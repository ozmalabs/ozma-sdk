# SPDX-License-Identifier: MIT
import unittest
from unittest.mock import patch

from ozma_sdk import ozmapack_recovery_accounting as recovery
from ozma_sdk.ozmapack import CHUNK, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup
from test_ozmapack_layouts import MemoryPack


class MaximumRecovery(unittest.TestCase):
    def setUp(self):
        self.p = p = self.enterContext(MemoryPack())
        with p.workspace(expected=p.head) as w:
            rev = w.put('zero',b'')
        self.key = _leaf(b'')
        self.calls = []
        plan = LeafPlan(0,('r',),(XorGroup('g',('a','b','p')),))
        self.opts = dict(expected_head=p.head,scope='test',pins=[Pin(p.head,'zero','native',rev)]*2,
                         entries=[(self.key,plan)]*8193,attempts=[(l,'id-'+l) for l in 'rabp'],
                         authorize=lambda k:k == self.key,original=lambda k,n:b'',
                         authorize_target=lambda k,l,s:k == self.key and s == 'id-'+l,
                         readback=self.read,max_blocks=1,max_edges=0,max_memberships=2,
                         max_entries=8193,max_locations=4,max_piece_bytes=0,max_reads=5,max_bytes=0)

    def read(self,l,n):
        self.calls.append((l,n))
        return PieceReadback(self.key,l,'id-'+l,b'')

    def check(self,**changes):
        return recovery.account_recovery_maximum(self.p,self.p.id,**(self.opts | changes))

    def test_zero_group_and_replica_fresh(self):
        def mixed(l,n):
            row = self.read(l,n)
            if l == 'r':
                raise Unavailable()
            if l == 'p':
                return PieceReadback(self.key,l,'previous',b'')
            return row
        with patch.object(recovery,'scrub_plans_maximum',wraps=recovery.scrub_plans_maximum) as scrub:
            r = self.check(readback=mixed)
            self.assertEqual(scrub.call_count,1)
        self.assertEqual((r.complete,r.all_matched,r.unconfirmed_count,r.authority),(True,False,2,'none'))
        self.assertEqual((r.confirmed_bytes,r.missing_bytes,r.conflicting_bytes,r.outstanding_bytes),(0,0,0,0))
        self.assertEqual([t.outcome for t in r.targets],['target_unavailable','matched','matched','wrong_identity'])
        fresh = self.check()
        self.assertTrue(fresh.all_matched)
        self.assertEqual(self.calls,[(l,0) for l in 'rabp']*2)

    def test_no_partial_rows_or_totals(self):
        def missing(*args):
            raise Unavailable()
        for kw,reason in ((dict(max_reads=4,readback=missing),'reads'),(dict(attempts=[]),'missing_stage'),
                          (dict(original=missing),'source_unavailable'),
                          (dict(attempts=self.opts['attempts'][:-1]),'missing_stage')):
            r = self.check(**kw)
            self.assertEqual((r.reason,r.complete,r.all_matched,r.targets),(reason,False,False,()))
            self.assertEqual((r.confirmed_bytes,r.missing_bytes,r.conflicting_bytes,r.outstanding_bytes,
                              r.unconfirmed_count),(None,)*5)

    def test_final_accounting_grants_and_drift(self):
        seen = []
        def final(k,l,s):
            seen.append(l)
            return seen.count('r') < 4
        with self.assertRaisesRegex(PermissionError,'recovery observation revoked'):
            self.check(authorize_target=final)
        self.assertEqual(len(self.calls),4)
        seen.clear()
        def drift(k,l,s):
            if not final(k,l,s):
                with self.p.workspace(expected=self.p.head) as w:
                    w.put('late',b'x')
            return True
        with self.assertRaisesRegex(ValueError,'stale|changed'):
            self.check(authorize_target=drift)

    def test_explicit_limits_and_ambiguous_bindings(self):
        for field in self.opts:
            if field.startswith('max_'):
                with self.assertRaises(TypeError):
                    recovery.account_recovery_maximum(self.p,self.p.id,**{k:v for k,v in self.opts.items() if k!=field})
        for kw in (dict(entries=self.opts['entries'][:8192]),dict(max_entries=8192),dict(max_reads=97795),
                   dict(max_bytes=97794*CHUNK+1),dict(max_locations=3),dict(expected_head='0'*64),
                   dict(attempts=[('r','x'),('r','y')]),dict(attempts=[('a','x'),('r','x')]),
                   dict(attempts=[('other','id')]),dict(attempts={'r':'id'}),
                   dict(entries=[(self.key,LeafPlan(1,('r',)))]*8193,max_piece_bytes=1)):
            with self.assertRaises(ValueError):
                self.check(**kw)
        self.assertFalse(self.calls)

    def test_legacy_equivalence(self):
        opts = {k:v for k,v in self.opts.items() if k not in ('max_entries','max_locations','max_piece_bytes')}
        with self.assertRaises(ValueError):
            recovery.account_recovery(self.p,self.p.id,**opts)
        opts['entries'] = opts['entries'][:1]
        for n in (0,4,5):
            old = recovery.account_recovery(self.p,self.p.id,**(opts | dict(max_reads=n)))
            self.assertEqual(self.check(max_reads=n),old)
