# SPDX-License-Identifier: MIT
import unittest
from dataclasses import replace

from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_plan_scrub import scrub_plans_large
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup
from ozma_sdk.ozmapack_recovery_accounting import account_recovery
from test_ozmapack_layouts import MemoryPack


class Recovery(unittest.TestCase):
    def setUp(self):
        self.p = MemoryPack()
        self.addCleanup(self.p.close)
        self.old, self.new = _leaf(b'old'), _leaf(b'next')
        self.data = {self.old:b'old', self.new:b'next'}
        points = []
        for raw in self.data.values():
            with self.p.workspace(expected=self.p.head) as w:
                rev = w.put('x',raw)
            points.append(Pin(self.p.head,'x','native',rev))
        old = LeafPlan(3,('r',),(XorGroup('g',('a','b','p')),))
        self.entries = ((self.old,old),(self.new,LeafPlan(4,('n',))),(self.old,old))
        self.records = {loc:PieceReadback(k,loc,'try-'+loc,data) for k,v in self.entries[:2]
                        for loc,data in prepare_leaf(k,self.data[k],plan=v).items()}
        self.calls = []
        self.opts = dict(expected_head=self.p.head,scope='example',pins=points+points[:1],entries=self.entries,
                         attempts=tuple((l,r.stage) for l,r in self.records.items()),
                         authorize=self.data.__contains__,original=lambda k,n:self.data[k],
                         authorize_target=lambda *_:True,readback=self.read,
                         max_reads=7,max_bytes=20,max_blocks=2,max_edges=0,max_memberships=3)

    def read(self,loc,n):
        self.calls.append(loc)
        if loc not in self.records:
            raise Unavailable()
        return self.records[loc]

    def check(self,**changes):
        return account_recovery(self.p,self.p.id,**(self.opts | changes))

    def test_history_repeats_padded_group_and_fresh_recheck(self):
        self.p.db.execute('PRAGMA query_only=ON')
        before = self.records.copy()
        self.records['p'] = replace(before['p'],stage='stale')
        self.records['r'] = replace(before['r'],data=b'bad')
        del self.records['n']
        result = self.check()
        self.assertTrue(result.complete)
        self.assertEqual((result.all_matched,result.unconfirmed_count),(False,3))
        self.assertEqual((result.confirmed_bytes,result.missing_bytes,result.conflicting_bytes,
                          result.outstanding_bytes,result.authority),(4,4,5,9,'none'))
        self.assertEqual(self.calls,['r','a','b','p','n'])
        self.assertEqual([x.outcome for x in result.targets],
                         ['mismatch','matched','matched','wrong_identity','target_unavailable'])
        parity = result.targets[3]
        self.assertEqual((parity.location,parity.stage,parity.piece.digest,parity.piece.role,
                          parity.piece.group,parity.piece.length),('p','try-p',self.old,'parity','g',2))
        self.records = before
        fresh = self.check()
        self.assertEqual((fresh.all_matched,fresh.unconfirmed_count),(True,0))
        self.assertEqual((fresh.confirmed_bytes,fresh.outstanding_bytes,len(self.calls)),(13,0,10))

    def test_digest_read_does_not_confirm_current_attempt(self):
        from ozma_sdk.ozmapack_reader import leaf_reader

        self.records['n'] = replace(self.records['n'], stage='prior')
        read = leaf_reader(authorize=self.data.__contains__, plan=dict(self.entries).__getitem__,
                           fetch=lambda loc,n: self.read(loc,n).data)
        self.assertEqual(read(self.new), b'next')
        result = self.check()
        self.assertTrue(result.complete)
        self.assertEqual(result.targets[-1].outcome, 'wrong_identity')
        self.assertEqual((result.confirmed_bytes,result.missing_bytes,result.conflicting_bytes), (9,0,4))

    def test_wrong_identity_is_never_absence(self):
        original = self.records['p']
        for changed in (dict(location='a'),dict(key=self.new),dict(stage='other')):
            self.records['p'] = replace(original,**changed)
            r = self.check()
            self.assertEqual((r.missing_bytes,r.conflicting_bytes,r.targets[3].outcome),(0,2,'wrong_identity'))

    def test_incomplete_withholds_every_target_and_total(self):
        def original(k,n):
            if k == self.new:
                raise Unavailable()
            return self.data[k]
        del self.records['r']  # even an observed miss must not escape
        for kw in (dict(max_reads=6),dict(max_bytes=19),dict(original=original),
                   dict(attempts=self.opts['attempts'][:-1]),dict(attempts=())):
            r = self.check(**kw)
            self.assertFalse(r.complete)
            self.assertEqual((r.all_matched,r.unconfirmed_count),(False,None))
            self.assertEqual((r.targets,r.confirmed_bytes,r.missing_bytes,r.conflicting_bytes,
                              r.outstanding_bytes),((),None,None,None,None))

    def test_duplicate_unknown_and_invalid_inputs_before_reads(self):
        pairs = self.opts['attempts']
        for attempts in (pairs+pairs[:1],pairs+(('r','other'),),pairs[:-1]+(('n','try-r'),),
                         pairs+(('other','other'),),dict(pairs),pairs*14000):
            with self.assertRaises(ValueError):
                self.check(attempts=attempts)
        for kw in (dict(expected_head='0'*64),dict(max_reads=True),dict(max_blocks=1),
                   dict(max_memberships=2),dict(entries=self.entries[:1]),
                   dict(entries=self.entries+((self.new,LeafPlan(4,('r',))),))):
            with self.assertRaises(ValueError):
                self.check(**kw)
        self.assertFalse(self.calls)

    def test_revocation_during_and_after_readback(self):
        for kw in (dict(authorize=lambda k:False),dict(authorize_target=lambda *_:1)):
            with self.assertRaises(PermissionError):
                self.check(**kw)
        self.assertFalse(self.calls)
        with self.assertRaises(PermissionError):
            self.check(authorize_target=lambda *_:not self.calls)
        self.assertEqual(self.calls,['r'])
        self.calls.clear()
        with self.assertRaisesRegex(PermissionError,'revoked'):
            self.check(authorize=lambda k:k != self.old or 'n' not in self.calls)
        self.assertEqual(self.calls[-1],'n')

    def test_aligned_publication_on_last_read_requires_reopen(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from ozma_sdk.ozmapack import Package

        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'aligned'
            compact = Path(tmp)/'compact'
            self.p.snapshot(compact)
            with Package.open(compact) as src:
                src.snapshot(path, alignment=4096)
            def publish(loc, n):
                if loc == 'n':
                    with Package.open(path, writable=True) as writer:
                        with writer.workspace(expected=writer.head) as w:
                            w.put('alias', b'next')
                return self.read(loc, n)
            with Package.open(path) as p:
                with self.assertRaisesRegex(ValueError, 'stale volume'):
                    account_recovery(p, p.id, **(self.opts | dict(readback=publish)))
                self.assertEqual(self.calls, ['r','a','b','p','n'])
            with Package.open(path) as p:
                alias = Pin(p.head, 'alias', 'native', p.resolve('alias').revision)
                opts = self.opts | dict(expected_head=p.head, pins=self.opts['pins']+[alias], max_memberships=4)
                fresh = account_recovery(p, p.id, **opts)
                self.assertEqual((len(fresh.targets), fresh.confirmed_bytes, fresh.outstanding_bytes), (5,13,0))

    def test_independent_same_head_publication_on_last_read(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from ozma_sdk.ozmapack import Package
        from ozma_sdk.ozmapack_recovery_accounting import account_recovery_maximum

        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'aligned'
            compact = Path(tmp)/'compact'
            self.p.snapshot(compact)
            with Package.open(compact) as src:
                src.snapshot(path, alignment=4096)

            def readback(loc,n):
                if loc == 'n':
                    with Package.open(path,writable=True) as writer:
                        volume = writer.volume
                        volume.begin()
                        try:
                            volume.publish(writer.head)
                        finally:
                            volume.unlock()
                return self.read(loc,n)

            for fn,extra in ((account_recovery,{}),(account_recovery_maximum,
                    dict(entries=self.entries*2731,max_entries=8193,max_locations=5,max_piece_bytes=13))):
                opts = self.opts | extra
                with self.subTest(api=fn.__name__), Package.open(path) as reader:
                    with self.assertRaisesRegex(ValueError,'stale volume'):
                        fn(reader,reader.id,**(opts | dict(readback=readback)))
                    self.assertEqual(reader.volume.latest()[0],reader.volume.serial+1)
                    self.calls.clear()
                    with self.assertRaisesRegex(ValueError,'stale volume'):
                        fn(reader,reader.id,**opts)
                    self.assertFalse(self.calls)
                with Package.open(path) as fresh:
                    self.assertEqual(fresh.head,opts['expected_head'])
                    self.assertTrue(fn(fresh,fresh.id,**opts).all_matched)

    def test_callback_errors_and_changed_head(self):
        def fail(*args):
            raise OSError('transport')
        with self.assertRaises(OSError):
            self.check(readback=fail)
        def drift(loc,n):
            if loc == 'n':
                with self.p.workspace(expected=self.p.head) as w:
                    w.put('late',b'x')
            return self.read(loc,n)
        with self.assertRaisesRegex(ValueError,'stale'):
            self.check(readback=drift)


class EmptyTargets(unittest.TestCase):
    def setUp(self):
        self.p = MemoryPack()
        self.addCleanup(self.p.close)
        self.key = _leaf(b'')
        with self.p.workspace(expected=self.p.head) as w:
            rev = w.put('empty',b'')
        self.pin = Pin(self.p.head,'empty','native',rev)
        self.calls = []
        self.replica = LeafPlan(0,('r',))
        self.coded = LeafPlan(0,groups=(XorGroup('g',('a','b','p')),))

    def observe(self,plan,*,absent=(),stale=(),corrupt=(),mixed=False,**changes):
        pins = [self.pin,self.pin]
        entries = [(self.key,plan)]*2
        data = {self.key:b''}
        if mixed:
            with self.p.workspace(expected=self.p.head) as w:
                rev = w.put('full',b'abc')
            pins.append(Pin(self.p.head,'full','native',rev))
            entries.append((_leaf(b'abc'),LeafPlan(3,('full',))))
            data[_leaf(b'abc')] = b'abc'
        records = {l:PieceReadback(k,l,'try-'+l,b) for k,v in dict(entries).items()
                   for l,b in prepare_leaf(k,data[k],plan=v).items()}

        def read(loc,n):
            self.calls.append((loc,n))
            if loc in absent:
                raise Unavailable()
            row = records[loc]
            if loc in corrupt:
                return replace(row,data=b'unexpected')
            return replace(row,stage='old') if loc in stale else row

        opts = dict(scope='test',pins=pins,entries=entries,authorize=data.__contains__,
                    original=lambda k,n:data[k],authorize_target=lambda *_:True,readback=read,
                    max_reads=len(records)+len(data),max_bytes=6 if mixed else 0,
                    max_blocks=len(data),max_edges=0,max_memberships=len(pins)) | changes
        attempts = opts.pop('attempts',tuple((l,r.stage) for l,r in records.items()))
        r = account_recovery(self.p,self.p.id,expected_head=self.p.head,attempts=attempts,**opts)
        calls = self.calls.copy()
        self.calls.clear()
        scrub = scrub_plans_large(self.p,self.p.id,stages=dict(attempts),**opts)
        self.assertEqual(self.calls,calls)
        self.calls.clear()
        self.assertIs(r.all_matched,scrub.all_matched)
        self.assertEqual(r.unconfirmed_count,len(scrub.unconfirmed) if r.complete else None)
        self.assertEqual(r.authority,'none')
        return r,calls

    def test_replica_zero_expected_bytes_all_outcomes(self):
        for opts,outcome in (({},'matched'),({'absent':('r',)},'target_unavailable'),
                             ({'stale':('r',)},'wrong_identity'),({'corrupt':('r',)},'mismatch')):
            r,calls = self.observe(self.replica,**opts)
            self.assertTrue(r.complete)
            self.assertEqual(calls,[('r',0)])
            self.assertEqual([t.outcome for t in r.targets],[outcome])
            self.assertEqual((r.confirmed_bytes,r.missing_bytes,r.conflicting_bytes,r.outstanding_bytes),(0,0,0,0))
            self.assertEqual((r.all_matched,r.unconfirmed_count),(not opts,int(bool(opts))))

    def test_empty_group_and_mixed_sizes(self):
        r,calls = self.observe(self.coded)
        self.assertEqual(calls,[('a',0),('b',0),('p',0)])
        self.assertTrue(r.all_matched)
        r,_ = self.observe(self.coded,absent=('a',),stale=('p',),mixed=True)
        self.assertEqual((r.complete,r.all_matched,r.unconfirmed_count),(True,False,2))
        self.assertEqual((r.confirmed_bytes,r.outstanding_bytes),(3,0))

    def test_partial_zero_byte_observations_withhold_counts(self):
        r,calls = self.observe(self.coded,absent=('a',),max_reads=2)
        self.assertEqual(calls,[('a',0)])
        self.assertEqual((r.reason,r.targets,r.outstanding_bytes,r.unconfirmed_count,r.all_matched),
                         ('reads',(),None,None,False))
        r,calls = self.observe(self.replica,attempts=())
        self.assertEqual((calls,r.complete,r.all_matched,r.unconfirmed_count),([],False,False,None))

    def test_empty_target_denial_and_no_declared_locations(self):
        with self.assertRaises(PermissionError):
            self.observe(self.replica,authorize_target=lambda *_:False)
        self.assertFalse(self.calls)
        r,_ = self.observe(self.replica)
        # A manually constructed empty observation must not pass vacuously.
        self.assertFalse(replace(r,targets=()).all_matched)
        with self.assertRaises(ValueError):
            account_recovery(self.p,self.p.id,[self.pin],[(self.key,LeafPlan(0))],
                expected_head=self.p.head,scope='test',attempts=(),authorize=lambda *_:True,
                original=lambda *_:b'',authorize_target=lambda *_:True,readback=lambda *_:None,
                max_reads=2,max_bytes=0,max_blocks=1,max_edges=0,max_memberships=1)
