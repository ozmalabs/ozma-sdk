# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk.ozmapack import CHUNK, Package, _leaf
from ozma_sdk.ozmapack_attempt_range import read_attempt_range
from ozma_sdk.ozmapack_attempt_reader import attempt_leaf_reader
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup


class RangeBudget(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src, self.thin = Path(tmp.name)/'src', Path(tmp.name)/'thin'
        self.full = b'x'*CHUNK
        self.raw = self.full*2 + b'abcde'
        self.a, self.b = _leaf(self.full), _leaf(b'abcde')
        blobs = {}
        with Package.create(self.src, package_id='test') as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x',self.raw)
            self.pin = Pin(p.head,'x','native',rev)
            p.thin(self.thin,publish=blobs.__setitem__)
        self.p = Package.open(self.thin)
        self.addCleanup(self.p.close)
        self.calls, self.selected = [], []
        self.records, self.choices = {}, {}
        plans = {self.a:LeafPlan(CHUNK,('first','other')),
                 self.b:LeafPlan(5,groups=(XorGroup('g',('left','right','parity')),))}
        for k,v in plans.items():
            pieces = prepare_leaf(k,blobs[k],plan=v)
            self.choices[k] = (v,tuple((l,'id-'+l) for l in pieces))
            for l,data in pieces.items():
                self.records[l] = PieceReadback(k,l,'id-'+l,data)
        self.records['first'] = replace(self.records['first'],stage='old')
        self.opts = dict(authorize=self.choices.__contains__,select=self.select,
                         authorize_target=lambda *_:True,readback=self.readback,
                         max_fetches=3,max_bytes=2*CHUNK,max_total_fetches=7,max_total_bytes=4*CHUNK+9)

    def select(self,key):
        self.selected.append(key)
        return self.choices[key]

    def readback(self,loc,n):
        self.calls.append((loc,n))
        if loc == 'left':
            raise Unavailable()
        return self.records[loc]

    def run_read(self,**kw):
        return read_attempt_range(self.p,'test',self.pin,CHUNK-1,CHUNK+3,**(self.opts | kw))

    def test_exact_and_repeated_digest(self):
        for _ in range(2):
            self.calls.clear()
            self.selected.clear()
            r = self.run_read()
            self.assertEqual(r.data,self.raw[CHUNK-1:2*CHUNK+2])
            self.assertEqual((r.leaf_visits,r.attempts,r.requested_bytes),(3,7,4*CHUNK+9))
            self.assertEqual(self.calls,[('first',CHUNK),('other',CHUNK)]*2 +
                             [('left',3),('right',3),('parity',3)])
            self.assertEqual(self.selected,[self.a,self.a,self.b])
            self.assertIsNone(self.p.blocks)
            self.assertIsNone(self.p.block_cache_info())

    def test_no_partial_read_or_budget_reset(self):
        for kw in (dict(max_total_fetches=6),dict(max_total_bytes=4*CHUNK+8)):
            self.calls.clear()
            with self.assertRaisesRegex(ValueError,'range .* limit'):
                self.run_read(**kw)
            self.assertEqual((len(self.calls),sum(n for _,n in self.calls)),(6,4*CHUNK+6))
        self.calls.clear()
        with self.assertRaises(Unavailable):
            self.run_read(max_fetches=2)
        self.assertEqual(len(self.calls),6)
        self.calls.clear()
        with self.assertRaisesRegex(ValueError,'attempt byte'):
            self.run_read(max_bytes=2*CHUNK-1)
        self.assertEqual(len(self.calls),1)

    def test_short_and_corrupt_replies_charge_full_request(self):
        for data in (b'x',b'y'*CHUNK):
            self.records['first'] = replace(self.records['first'],stage='id-first',data=data)
            r = self.run_read()
            self.assertEqual(r.requested_bytes,4*CHUNK+9)

    def test_denial_and_transport_are_terminal(self):
        with self.assertRaises(PermissionError):
            self.run_read(authorize=lambda k:k != self.b)
        self.assertEqual(len(self.calls),4)
        self.calls.clear()
        with self.assertRaises(PermissionError):
            self.run_read(authorize_target=lambda k,l,s:l != 'right')
        self.assertEqual(len(self.calls),5)
        def fail(loc,n):
            if loc == 'right':
                raise TimeoutError('late')
            return self.readback(loc,n)
        with self.assertRaisesRegex(TimeoutError,'late'):
            self.run_read(readback=fail)

    def test_earlier_access_revoked_on_last_piece(self):
        for leaf in (False,True):
            self.calls.clear()
            def allowed(k):
                return k != self.a or ('parity',3) not in self.calls
            kw = dict(authorize=allowed) if leaf else dict(authorize_target=lambda k,l,s:allowed(k))
            with self.assertRaisesRegex(PermissionError,'range access revoked'):
                self.run_read(**kw)
            self.assertEqual(len(self.calls),7)

    def test_zero_range_and_invalid_scope(self):
        zero = self.opts | dict(max_total_bytes=0,max_total_fetches=0)
        for start,n in ((0,0),(len(self.raw),1)):
            r = read_attempt_range(self.p,'test',self.pin,start,n,**zero)
            self.assertEqual((r.data,r.leaf_visits,r.attempts,r.requested_bytes),(b'',0,0,0))
        for kw in (dict(max_total_bytes=True),dict(max_total_fetches=-1),dict(max_total_bytes=(128<<20)+1),
                   dict(max_total_fetches=65537),dict(max_total_bytes=0),dict(max_total_fetches=0)):
            with self.assertRaises(ValueError):
                self.run_read(**kw)
        with self.assertRaises(ValueError):
            read_attempt_range(self.p,'test',self.pin,0,(8<<20)+1,**self.opts)
        with self.assertRaises(ValueError):
            read_attempt_range(self.p,'test',replace(self.pin,revision='0'*64),0,1,**self.opts)
        with Package.open(self.src) as local, self.assertRaisesRegex(ValueError,'external leaf'):
            read_attempt_range(local,'test',self.pin,0,1,**self.opts)
        self.assertFalse(self.calls)

    def test_historical_and_relaid_shared_tail_charge_independently(self):
        from ozma_sdk.ozmapack_checked_batch import checked_batch_relayout

        with Package.open(self.src,writable=True) as writer:
            change = checked_batch_relayout(writer,'test',((self.pin,'paged'),),
                expected_head=self.pin.generation, authorize=lambda pkg,h,r:
                    (pkg,h,r) == ('test',self.pin.generation,((self.pin,'paged'),)),
                max_bytes=3*CHUNK,max_blocks=128,max_operations=512,max_new_bytes=3*CHUNK)
            path = self.src.parent/'both'
            writer.thin(path,publish=lambda *_:None)
        with Package.open(path) as p:
            for point in (self.pin, change.pins[0]):
                self.calls.clear()
                r = read_attempt_range(p,'test',point,2*CHUNK,5,
                    **(self.opts | dict(max_total_fetches=3,max_total_bytes=9)))
                self.assertEqual((r.data,r.leaf_visits,r.attempts,r.requested_bytes),(b'abcde',1,3,9))
                self.assertEqual(self.calls,[('left',3),('right',3),('parity',3)])
            self.assertEqual(self.selected,[self.b,self.b])

    def test_existing_warm_handle_is_untouched(self):
        ordinary = attempt_leaf_reader(**{k:v for k,v in self.opts.items() if not k.startswith('max_total')})
        with Package.open(self.thin,blocks=ordinary) as p:
            p.enable_block_cache(max_bytes=CHUNK,authorize=lambda _:True,admit=lambda *_:True)
            self.assertEqual(p.resolve('x').read(0,1),b'x')
            before = p.block_cache_info()
            with self.assertRaisesRegex(ValueError,'bare compact'):
                read_attempt_range(p,'test',self.pin,0,1,**self.opts)
            self.assertEqual(p.block_cache_info(),before)
            self.assertIs(p.blocks,ordinary)

    def test_catalog_changed_during_final_readback(self):
        def publish(loc,n):
            if loc == 'parity':
                with Package.open(self.thin,writable=True) as writer:
                    with writer.workspace(expected=writer.head) as w:
                        w.put('extra',b'new')
            return self.readback(loc,n)
        with self.assertRaisesRegex(ValueError,'catalog changed'):
            self.run_read(readback=publish)
        self.assertEqual(len(self.calls),7)
        self.assertIsNone(self.p.blocks)
        self.assertIsNone(self.p.block_cache_info())
        self.calls.clear()
        self.assertEqual(self.run_read().attempts,7)
        self.assertEqual(len(self.calls),7)
