# SPDX-License-Identifier: MIT
from dataclasses import replace
import unittest
from unittest.mock import patch

import test_ozmapack_staging_maximum as fixture
from ozma_sdk import ozmapack_staging_divergence as diag
from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import Unavailable


class Divergence(unittest.TestCase):
    def setUp(self):
        f = fixture.MaximumStaging()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.p = f.p
        self.stored = dict(f.opts['baseline_attempts'])
        self.wanted = dict(f.opts['union_attempts'])
        self.calls = []
        self.opts = f.opts | dict(expected_head=self.p.head,authorize=lambda k:k in (_leaf(b''),_leaf(b'abc')),
            original=lambda k,n:b'abc' if n else b'',authorize_target=lambda k,l,s:self.wanted[l] == s,
            readback=self.read,max_reads=8,max_bytes=15)

    def read(self,l,n):
        self.calls.append(l)
        if l not in self.stored:
            raise Unavailable()
        data = dict(r=b'abc',fresh=b'abc',a=b'ab',b=b'c\0',p=b'\x02b',z=b'')
        return PieceReadback(_leaf(b'' if l == 'z' else b'abc'),l,self.stored[l],data[l])

    def check(self,**changes):
        return diag.diagnose_staging_divergence(self.p,self.p.id,**(self.opts | changes))

    def test_three_sets_and_retained_empty(self):
        self.stored['b'] = self.wanted['b']
        del self.stored['r']
        r = self.check()
        self.assertEqual([t.location for t in r.predicted_matched],['b'])
        self.assertEqual([t.location for t in r.predicted_unconfirmed],['fresh','p','z'])
        self.assertEqual([t.location for t in r.unexpected_unconfirmed],['r'])
        self.assertEqual(r.authority,'none')
        self.stored.update(self.wanted)
        same = self.opts['baseline_attempts'][:-1]+[('z',self.wanted['z'])]
        for missing in (False,True):
            if missing:
                del self.stored['z']
            else:
                self.stored['z'] = 'wrong'
            r = self.check(baseline_attempts=same)
            self.assertFalse(r.predicted_unconfirmed)
            row, = r.unexpected_unconfirmed
            self.assertEqual((row.location,row.piece.length,row.outcome),
                             ('z',0,'target_unavailable' if missing else 'wrong_identity'))

    def test_incomplete_and_denial(self):
        for kw in (dict(max_reads=7),dict(max_bytes=14)):
            with self.assertRaisesRegex(ValueError,'incomplete recovery'):
                self.check(**kw)
        with self.assertRaises(PermissionError):
            self.check(authorize_target=lambda k,l,s:l != 'p')

    def test_invalid_selection_before_transport(self):
        for kw in (dict(expected_head='0'*64),dict(scope=''),dict(current_pins=[]),
                   dict(union_attempts=self.opts['union_attempts'][:-1]),
                   dict(baseline_attempts=self.opts['baseline_attempts'][1:]),
                   dict(union_attempts=self.opts['union_attempts'][:-1]+[('z','id-drop')])):
            with self.assertRaises(ValueError):
                self.check(**kw)
        self.assertFalse(self.calls)

    def test_reject_substituted_recovery_rows_or_selection(self):
        original = diag.account_recovery_maximum
        def substitute(*args,**kw):
            r = original(*args,**kw)
            return edit(r)
        for edit in (lambda r:replace(r,scope='another'),lambda r:replace(r,head='0'*64),
                     lambda r:replace(r,package_id='other'),lambda r:replace(r,pins=r.pins[:-1]),
                     lambda r:replace(r,pins=r.pins[1:]+r.pins[:1]),
                     lambda r:replace(r,targets=r.targets[1:]),
                     lambda r:replace(r,targets=r.targets+r.targets[:1]),
                     lambda r:replace(r,targets=(replace(r.targets[0],stage='other'),)+r.targets[1:]),
                     lambda r:replace(r,targets=(replace(r.targets[0],piece=r.targets[-1].piece),)+r.targets[1:])):
            with patch.object(diag,'account_recovery_maximum',side_effect=substitute),self.assertRaises(ValueError):
                self.check()

    def test_inflight_input_lists_frozen(self):
        def fetch(l,n):
            self.opts['union_attempts'].clear()
            self.opts['baseline_pins'].clear()
            return self.read(l,n)
        r = self.check(readback=fetch)
        self.assertEqual((len(r.baseline_pins),len(r.predicted_unconfirmed)),(2,4))

    def test_drift_between_passes(self):
        estimate = diag.estimate_attempt_staging_maximum
        def change(*args,**kw):
            result = estimate(*args,**kw)
            self.p.db.execute('PRAGMA query_only=OFF')
            with self.p.workspace(expected=self.p.head) as w:
                w.put('later',b'new')
            return result
        with patch.object(diag,'estimate_attempt_staging_maximum',side_effect=change):
            with self.assertRaisesRegex(ValueError,'catalog'):
                self.check()
        self.assertFalse(self.calls)

    def test_wrong_split_and_substituted_rotation(self):
        estimate = diag.estimate_attempt_staging_maximum
        def change(*args,**kw):
            r = estimate(*args,**kw)
            if wrong_split:
                history = replace(r.delta.history,baseline_count=1)
                return replace(r,delta=replace(r.delta,history=history))
            return replace(r,rotated=())
        for wrong_split in (True,False):
            with patch.object(diag,'estimate_attempt_staging_maximum',side_effect=change):
                with self.assertRaisesRegex(ValueError,'different'):
                    self.check()
