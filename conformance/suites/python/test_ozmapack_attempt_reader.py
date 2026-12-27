# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk.ozmapack import CHUNK, Package, _leaf
from ozma_sdk.ozmapack_attempt_reader import attempt_leaf_reader
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup, leaf_reader


class Attempts(unittest.TestCase):
    def setUp(self):
        self.raw = b'abcde'
        self.key = _leaf(self.raw)
        self.plan = LeafPlan(5, ('r','s'), (XorGroup('g', ('a','b','p')),))
        self.rows = {loc:PieceReadback(self.key,loc,'try-'+loc,data)
                     for loc,data in prepare_leaf(self.key,self.raw,plan=self.plan).items()}
        self.stages = {loc:row.stage for loc,row in self.rows.items()}
        self.calls = []
        self.opts = dict(authorize=lambda key:key == self.key,
                         select=lambda key:(self.plan, tuple(self.stages.items())),
                         authorize_target=lambda key,loc,stage:stage == self.stages[loc],
                         readback=self.read, max_fetches=5, max_bytes=19)

    def read(self, loc, n):
        self.calls.append((loc,n))
        if loc not in self.rows:
            raise Unavailable()
        return self.rows[loc]

    def reader(self, **kw):
        return attempt_leaf_reader(**(self.opts | kw))

    def test_identity_and_alternate_copy(self):
        reader = self.reader()
        initial = self.rows['r']
        for change in (dict(key='0'*64),dict(location='s'),dict(stage='obsolete')):
            self.calls.clear()
            self.rows['r'] = replace(initial,**change)
            self.assertEqual(reader(self.key),self.raw)
            self.assertEqual(self.calls,[('r',5),('s',5)])
        self.rows['r'] = initial
        self.calls.clear()
        self.assertEqual(reader(self.key),self.raw)
        self.assertEqual(self.calls,[('r',5)])

    def test_stale_only_copy_preserves_digest_reader(self):
        self.plan = LeafPlan(5, ('r',))
        self.stages = {'r':'new'}
        legacy = leaf_reader(authorize=self.opts['authorize'], plan=lambda _:self.plan,
                             fetch=lambda loc,n:self.read(loc,n).data)
        self.assertEqual(legacy(self.key),self.raw)
        with self.assertRaises(Unavailable):
            self.reader()(self.key)

    def test_mixed_budget_stale_data_and_odd_xor(self):
        del self.rows['r']
        self.rows['s'] = replace(self.rows['s'],data=b'bad!!')
        self.rows['a'] = replace(self.rows['a'],stage='stale')
        self.assertEqual(self.reader()(self.key),self.raw)
        self.assertEqual(self.calls,[('r',5),('s',5),('a',3),('b',3),('p',3)])
        for kw,exc in ((dict(max_fetches=4),Unavailable),(dict(max_bytes=18),ValueError)):
            self.calls.clear()
            with self.assertRaises(exc):
                self.reader(**kw)(self.key)
            self.assertEqual(len(self.calls),4)
        self.rows['p'] = replace(self.rows['p'],stage='stale')
        with self.assertRaises(Unavailable):
            self.reader()(self.key)

    def test_sparse_group_and_no_cross_group_join(self):
        self.plan = LeafPlan(5, groups=(XorGroup('g', ('a',None,'p')),))
        self.stages = {k:self.stages[k] for k in ('a','p')}
        self.assertEqual(self.reader(max_bytes=6)(self.key),self.raw)
        self.plan = LeafPlan(5, groups=(XorGroup('g',('a',None,None)),XorGroup('h',(None,None,'p'))))
        self.calls.clear()
        with self.assertRaises(Unavailable):
            self.reader()(self.key)
        self.assertFalse(self.calls)

    def test_every_stale_xor_slot_and_length_boundary(self):
        for n in (0,1,2,3,CHUNK-1,CHUNK):
            raw = bytes(i % 251 for i in range(n))
            self.key = _leaf(raw)
            self.plan = LeafPlan(n, groups=self.plan.groups)
            self.stages = {loc:'try-'+loc for loc in ('a','b','p')}
            pieces = prepare_leaf(self.key,raw,plan=self.plan)
            for stale in pieces:
                with self.subTest(n=n,stale=stale):
                    self.calls.clear()
                    self.rows = {loc:PieceReadback(self.key,loc,'old' if loc == stale else self.stages[loc],data)
                                 for loc,data in pieces.items()}
                    width = (n+1)//2
                    count = 2 if stale == 'p' else 3
                    self.assertEqual(self.reader(max_fetches=count,max_bytes=count*width)(self.key),raw)
                    self.assertEqual(self.calls,[(loc,width) for loc in ('a','b','p')[:count]])

    def test_missing_duplicate_conflicting_and_unknown_stages(self):
        pairs = tuple(self.stages.items())
        for bad in (pairs[:-1], pairs+pairs[:1], pairs+(('r','other'),), pairs+(('extra','extra'),),
                    pairs[:-1]+(('p','try-r'),), pairs[:-1]+(('p',''),),pairs*7,dict(pairs),iter(pairs)):
            with self.assertRaises(ValueError):
                self.reader(select=lambda _:(self.plan,bad))(self.key)
        for kw in (dict(max_bytes=True),dict(max_bytes=32*CHUNK+1),dict(max_fetches=0),dict(max_fetches=33)):
            with self.assertRaises(ValueError):
                self.reader(**kw)
        self.assertFalse(self.calls)

    def test_revocation_on_success_miss_and_stale(self):
        for state in ('valid','stale','missing'):
            self.calls.clear()
            if state == 'stale':
                self.rows['r'] = replace(self.rows['r'],stage='stale')
            if state == 'missing':
                del self.rows['r']
            with self.assertRaises(PermissionError):
                self.reader(authorize_target=lambda *_:not self.calls)(self.key)
            self.assertEqual(self.calls,[('r',5)])
        self.calls.clear()
        with self.assertRaises(PermissionError):
            self.reader(authorize=lambda _:not self.calls)(self.key)
        self.assertEqual(self.calls,[('r',5)])

    def test_recheck_earlier_fragment_before_return(self):
        del self.rows['r'], self.rows['s']
        def live(key,loc,stage):
            return loc != 'a' or ('b',3) not in self.calls
        with self.assertRaises(PermissionError):
            self.reader(authorize_target=live)(self.key)
        self.assertEqual(self.calls[-1],('b',3))

    def test_denials_and_errors_are_terminal(self):
        def no_grant(*args):
            raise Unavailable()
        for opts in (dict(authorize=lambda _:1,select=lambda _:self.fail()),
                     dict(authorize_target=lambda *_:False),dict(authorize_target=no_grant)):
            with self.assertRaises(PermissionError):
                self.reader(**opts)(self.key)
        self.assertFalse(self.calls)
        for exc in (PermissionError,TimeoutError,OSError):
            def fail(loc,n):
                self.calls.append(loc)
                raise exc('terminal')
            self.calls.clear()
            with self.assertRaisesRegex(exc,'terminal'):
                self.reader(readback=fail)(self.key)
            self.assertEqual(self.calls,['r'])
        with self.assertRaises(TypeError):
            self.reader(readback=lambda *_:self.raw)(self.key)

    def test_shared_cache_hit_does_not_validate_new_attempt(self):
        with TemporaryDirectory() as tmp:
            src,thin = Path(tmp)/'source',Path(tmp)/'thin'
            with Package.create(src,package_id='test') as p:
                with p.workspace(expected=p.head) as w:
                    w.put('x',self.raw)
                old = p.head
                with p.workspace(expected=p.head) as w:
                    w.put('alias',self.raw)
                p.thin(thin,publish=lambda *_:None)
            self.plan = LeafPlan(5, ('r',))
            self.stages = {'r':'try-r'}
            grants = []
            with Package.open(thin,blocks=self.reader()) as p:
                p.enable_block_cache(max_bytes=5,authorize=lambda k:grants.append(k) is None,
                                     admit=lambda k,n:True)
                self.assertEqual(p.resolve('x',at=old).read(0,1),b'a')
                self.stages['r'] = 'new'
                self.assertEqual(p.resolve('alias').read(1,1),b'b')
                self.assertEqual((grants,self.calls),([self.key]*2,[('r',5)]))
                self.assertTrue(p.evict_block(self.key))
                with self.assertRaises(Unavailable):
                    p.resolve('alias').read(1,1)
                self.assertEqual(len(self.calls),2)

    def test_fresh_thin_range(self):
        with TemporaryDirectory() as tmp:
            src,thin = Path(tmp)/'source',Path(tmp)/'thin'
            with Package.create(src,package_id='example') as p:
                with p.workspace(expected=p.head) as w:
                    w.put('item',self.raw)
                p.thin(thin,publish=lambda *_:None)
            with Package.open(thin,blocks=self.reader()) as p:
                self.assertEqual(p.resolve('item').read(1,2),b'bc')
                self.stages.update({loc:'new-'+loc for loc in self.rows})
                with self.assertRaises(Unavailable):
                    p.resolve('item').read(1,2)
