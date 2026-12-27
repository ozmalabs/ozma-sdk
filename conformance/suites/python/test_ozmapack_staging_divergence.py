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

    def test_same_handle_same_head_serial_advance(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from ozma_sdk.ozmapack import Package

        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'aligned'
            compact = Path(tmp)/'compact'
            self.p.snapshot(compact)
            with Package.open(compact) as source:
                source.snapshot(path,alignment=4096)
            with Package.open(path,writable=True) as p:
                def observe(**kw):
                    return diag.diagnose_staging_divergence(p,p.id,**(self.opts | kw))

                def advance():
                    v = p.volume
                    v.begin()
                    try:
                        v.publish(p.head)
                    finally:
                        v.unlock()

                estimate = diag.estimate_attempt_staging_maximum
                def between(*args,**kw):
                    result = estimate(*args,**kw)
                    advance()
                    return result

                def late(loc,n):
                    if loc == 'z':
                        advance()
                    return self.read(loc,n)

                with self.subTest(phase='between'), patch.object(diag,'estimate_attempt_staging_maximum',between):
                    with self.assertRaisesRegex(ValueError,'stale volume'):
                        observe()
                    self.assertFalse(self.calls)
                self.calls.clear()
                with self.subTest(phase='last target'):
                    with self.assertRaisesRegex(ValueError,'stale volume'):
                        observe(readback=late)
                    self.assertEqual(self.calls[-1],'z')
                self.assertEqual((p.head,p.volume.serial,p.volume.latest()[0]),(self.opts['expected_head'],2,2))
                self.assertEqual(observe(),self.check())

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


class SmallDivergence(Divergence):
    def setUp(self):
        super().setUp()
        self.opts['union_entries'] = self.opts['union_entries'][:2]
        self.opts['max_union_entries'] = 2

    def test_reject_substituted_recovery_rows_or_selection(self):
        original = diag.account_recovery
        with patch.object(diag, 'account_recovery', side_effect=lambda *a, **kw:
                          replace(original(*a, **kw), head='0'*64)):
            with self.assertRaisesRegex(ValueError, 'different recovery selection'):
                self.check()

    def test_exact_limits_and_one_short(self):
        self.assertEqual(self.check().authority, 'none')
        self.assertEqual(len(self.calls), 6)
        for field, value in self.opts.items():
            if field.startswith('max_'):
                self.calls.clear()
                with self.subTest(field=field), self.assertRaises(ValueError):
                    self.check(**{field: value - 1})
                if field not in ('max_reads', 'max_bytes'):
                    self.assertFalse(self.calls)

    def test_rotated_historical_replicas_still_unconfirmed(self):
        from ozma_sdk.ozmapack_reader import LeafPlan

        older, current = self.opts['baseline_pins']
        historical = (_leaf(b'abc'), LeafPlan(3, ('r', 'fresh')))
        zero = self.opts['union_entries'][1]
        before = [('r', 'id-r'), ('fresh', 'id-fresh')]
        self.stored = {'r': 'stale', 'z': 'id-z'}  # correct bytes at r; second replica absent
        for rotated in (False, True):
            with self.subTest(rotated=rotated):
                self.wanted = dict([('r', 'new-r'), ('fresh', 'new-fresh')] if rotated else before)
                self.wanted['z'] = 'id-z'
                result = self.check(baseline_pins=[older], current_pins=[current],
                                    baseline_entries=[historical], union_entries=[historical, zero],
                                    baseline_attempts=before, union_attempts=list(self.wanted.items()))
                predicted, unexpected = result.predicted_unconfirmed, result.unexpected_unconfirmed
                self.assertEqual((len(predicted), len(unexpected)), (2, 0) if rotated else (0, 2))
                self.assertEqual({(t.piece.digest, t.location, t.outcome) for t in predicted + unexpected},
                                 {(historical[0], 'r', 'wrong_identity'),
                                  (historical[0], 'fresh', 'target_unavailable')})
                self.assertEqual([t.location for t in result.predicted_matched], ['z'])
                self.assertEqual(result.authority, 'none')

    def test_single_declaration_zero_staging(self):
        pin = self.opts['baseline_pins'][1:]
        entries = self.opts['baseline_entries'][1:]
        attempts = [('z', self.stored['z'])]
        result = self.check(baseline_pins=pin, current_pins=pin,
                            baseline_entries=entries, union_entries=entries,
                            baseline_attempts=attempts, union_attempts=attempts,
                            max_baseline_entries=1, max_union_entries=1,
                            max_baseline_locations=1, max_union_locations=1,
                            max_baseline_piece_bytes=0, max_union_piece_bytes=0,
                            max_staged_locations=0, max_staged_bytes=0,
                            max_reads=2, max_bytes=0, max_blocks=1, max_memberships=2,
                            authorize_target=lambda k, l, s: (l, s) == attempts[0])
        self.assertEqual(self.calls, ['z'])
        self.assertEqual((result.predicted_unconfirmed, result.predicted_matched,
                          result.unexpected_unconfirmed, result.authority), ((), (), (), 'none'))

    def test_raw_boundary_and_equivalent_rows(self):
        from ozma_sdk.ozmapack import CHUNK
        self.stored['b'] = self.wanted['b']
        del self.stored['r']
        rows = self.opts['union_entries']
        expected = self.check()
        for count in (2, 8192, 8193):
            entries = rows + rows[:1] * (count - 2)
            with self.subTest(count=count), \
                 patch.object(diag, 'account_recovery', wraps=diag.account_recovery) as small, \
                 patch.object(diag, 'account_recovery_maximum', wraps=diag.account_recovery_maximum) as large:
                self.calls.clear()
                report = self.check(union_entries=entries, max_union_entries=32768)
                self.assertEqual(report, expected)
                self.assertEqual(len(self.calls), 6)
                self.assertEqual((small.call_count, large.call_count), (int(count <= 8192), int(count > 8192)))
                self.calls.clear()
                with self.assertRaises(ValueError):
                    self.check(union_entries=entries, max_union_entries=count-1)
                self.assertFalse(self.calls)
            ceiling = 73728 if count <= 8192 else 97794
            args = dict(union_entries=entries, max_union_entries=count,
                        max_reads=ceiling, max_bytes=ceiling*CHUNK)
            self.assertEqual(self.check(**args), expected)
            for field in ('max_reads', 'max_bytes'):
                self.calls.clear()
                with self.assertRaisesRegex(ValueError, 'invalid scrub limits'):
                    self.check(**(args | {field: args[field]+1}))
                self.assertFalse(self.calls)

    def test_late_revocation(self):
        for target in (False, True):
            self.calls.clear()
            def grant(key):
                return target or len(self.calls) < 6 or key != _leaf(b'abc')
            def slot(key, loc, stage):
                return not target or len(self.calls) < 6 or loc != self.calls[0]
            with self.assertRaisesRegex(PermissionError, 'revoked'):
                self.check(authorize=grant, authorize_target=slot)
            self.assertEqual(len(self.calls), 6)
