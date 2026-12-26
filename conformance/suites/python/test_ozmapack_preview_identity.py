# SPDX-License-Identifier: MIT
import shutil
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_dependencies import Pin, dependencies_large
from ozma_sdk.ozmapack_batch_comparison import Context
from ozma_sdk.ozmapack_batch_relayout import estimate_batch_relayout
from ozma_sdk.ozmapack_preview_identity import PreviewManifest, verify_preview


class PreviewIdentity(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src, dst = Path(tmp.name)/'base', Path(tmp.name)/'preview'
        self.names = ('z', 'a')
        with Package.create(src, package_id='test') as p:
            with p.workspace(expected=p.head) as w:
                w.put('a', b'unchanged')
                w.put('z', b'z'*8192 + b'end')
            start = self.pins(p)
        shutil.copyfile(src, dst)
        self.src = self.open(src)
        self.ctx = Context('test', start[0].generation, start, '1'*64, '2'*64, '3'*64, '4'*64, 0)
        self.layouts = ('paged', 'stream')
        self.limits = dict(max_bytes=16384, max_blocks=64, max_operations=256, max_new_bytes=16384)
        self.batch = estimate_batch_relayout(self.src, 'test', tuple(zip(start,self.layouts)),
                                             expected_head=self.ctx.head, **self.limits)
        with Package.open(dst, writable=True) as p:
            with p.workspace(expected=p.head) as w:
                w.relayout('z', layout='paged', expected=start[0].revision, max_bytes=16384)
            points = start + self.pins(p)
            for i in range(2):
                with p.workspace(expected=p.head) as w:
                    w.patch('z', i, b'X', expected=points[-2].revision)
                points += self.pins(p)
            inv = dependencies_large(p,p.id,points,max_blocks=64,max_edges=128,max_memberships=256)
            self.m = PreviewManifest(self.ctx,self.layouts,p.head,points,inv.roots,tuple(f'{i:064x}' for i in range(8)))
        self.dst = self.open(dst)
        self.opts = dict(context=self.ctx,batch=self.batch,policy=tuple(zip(points,self.m.policy_ids)),
                         max_positions=8,max_inventory_blocks=64,max_edges=128,max_memberships=256,**self.limits)

    def open(self, path):
        p = Package.open(path)
        self.addCleanup(p.close)
        return p

    def pins(self, p):
        return tuple(Pin(p.head,k,'native',p.resolve(k).revision) for k in self.names)

    def check(self, manifest=None, **changes):
        return verify_preview(self.src,self.dst,manifest or self.m,**(self.opts | changes))

    def test_exact_limits_and_select_only(self):
        sql = []
        for p in (self.src,self.dst):
            p.db.execute('PRAGMA query_only=ON')
            p.db.set_trace_callback(sql.append)
        inv = dependencies_large(self.dst,'test',self.m.pins,max_blocks=64,max_edges=128,max_memberships=256)
        b = self.batch
        limits = dict(max_positions=8,max_inventory_blocks=len(inv.blocks),
                      max_memberships=sum(len(v.references) for v in inv.blocks.values()),
                      max_edges=sum(len(v.children) for v in inv.blocks.values()),max_bytes=b.logical_bytes,
                      max_operations=b.operations,max_blocks=b.output_blocks,max_new_bytes=b.new_bytes)
        self.assertIsNone(self.check(**limits))
        self.assertTrue(sql and all(s.lstrip().upper().startswith(('SELECT ', 'PRAGMA DATA_VERSION')) for s in sql))
        for key,n in limits.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check(**(limits | {key:n-1}))

    def test_noop_conversion_preserves_both_policy_positions(self):
        layouts = ('stream', 'stream')
        batch = estimate_batch_relayout(self.src, 'test', tuple(zip(self.ctx.pins, layouts)),
                                        expected_head=self.ctx.head, **self.limits)
        pins = self.ctx.pins * 2
        manifest = PreviewManifest(self.ctx, layouts, self.ctx.head, pins,
                                   self.m.roots[:2] * 2, self.m.policy_ids[:4])
        policy = tuple(zip(pins, manifest.policy_ids))
        opts = self.opts | dict(batch=batch, policy=policy)
        self.assertIsNone(verify_preview(self.src, self.src, manifest, **opts))
        # Identical pins can have different obligations before and after the decision.
        with self.assertRaisesRegex(ValueError, 'policy evidence'):
            verify_preview(self.src, self.src, manifest, **(opts | dict(policy=policy[:2] * 2)))

    def test_truncated_swapped_and_omitted_unchanged(self):
        for order in ((0,1,2,3,6,7),(0,1,2,3,4,6,5,7),(0,1,2,3,6,7,4,5),
                      (0,1,2,3,4,5),(0,1,2,3,4,5,6),(0,1,2,3,4,5,6,5)):
            m = replace(self.m, **{name:tuple(getattr(self.m,name)[i] for i in order)
                                   for name in ('pins','roots','policy_ids')})
            with self.subTest(order=order), self.assertRaises(ValueError):
                self.check(m,policy=tuple(zip(m.pins,m.policy_ids)))

    def test_policy_context_and_batch(self):
        for field in ('permissions','trace','protection','cache'):
            with self.assertRaises(ValueError):
                self.check(context=replace(self.ctx,**{field:'9'*64}))
        for opts in (dict(policy=None),dict(policy=self.opts['policy'][:-1]),dict(policy=self.opts['policy'][::-1]),
                     dict(batch=replace(self.batch,items=self.batch.items[::-1])),
                     dict(batch=replace(self.batch,new_bytes=0)),dict(max_positions=129),dict(max_memberships=True)):
            with self.assertRaises(ValueError):
                self.check(**opts)
        with self.assertRaises(ValueError):
            self.check(replace(self.m,roots=self.m.roots[:-1]+('0'*64,)))
        with self.assertRaises(ValueError):
            self.check(replace(self.m,layouts=self.layouts[::-1]))

    def test_unlisted_interleaved_generation_and_extra_binding(self):
        for separate in (True,False):
            path = self.dst.path.parent/str(separate)
            shutil.copyfile(self.src.path,path)
            with Package.open(path,writable=True) as p:
                with p.workspace(expected=p.head) as w:
                    w.relayout('z', layout='paged',expected=self.ctx.pins[0].revision,max_bytes=16384)
                points = self.ctx.pins+self.pins(p)
                if separate:
                    with p.workspace(expected=p.head) as w:
                        w.put('extra',b'outside')
                with p.workspace(expected=p.head) as w:
                    w.patch('z',0,b'!',expected=points[-2].revision)
                    if not separate:
                        w.put('extra',b'outside')
                points += self.pins(p)
                roots = tuple(p.resolve(v.resource,at=v.generation).root for v in points)
                m = replace(self.m,pins=points,roots=roots,tip=p.head,policy_ids=self.m.policy_ids[:6])
            with Package.open(path) as preview, self.assertRaises(ValueError):
                verify_preview(self.src,preview,m,**(self.opts | dict(policy=tuple(zip(points,m.policy_ids)))))

    def test_stale_tip_and_mutation_during_check(self):
        resolve = self.dst.resolve
        wrote = False
        def change(*args, **kw):
            nonlocal wrote
            if not wrote:
                with Package.open(self.dst.path,writable=True) as writer:
                    with writer.workspace(expected=writer.head) as w:
                        w.put('other',b'late')
                wrote = True
            return resolve(*args,**kw)
        with patch.object(self.dst,'resolve',side_effect=change), self.assertRaises(ValueError):
            self.check()
        self.assertTrue(wrote)
        with self.assertRaisesRegex(ValueError,'stale'):
            self.check()

    def test_broken_parent_lineage_and_evidence(self):
        for i, sql in enumerate(("UPDATE generations SET parent=NULL WHERE seq=2",
                                 "UPDATE changes SET previous=NULL WHERE seq=3",
                                 "UPDATE changes SET evidence='{} ' WHERE seq=4")):
            path = self.dst.path.parent/f'invalid-{i}'
            shutil.copyfile(self.dst.path,path)
            with Package.open(path,writable=True) as p:
                p.db.execute(sql)
            with Package.open(path) as p, self.assertRaises(ValueError):
                verify_preview(self.src,p,self.m,**self.opts)

    def test_same_conversion_root_but_changed_metadata(self):
        path = self.dst.path.parent/'metadata'
        shutil.copyfile(self.src.path,path)
        with Package.open(path,writable=True) as p:
            with p.workspace(expected=p.head) as w:
                w.put('z', b'z'*8192 + b'end', layout='paged', metadata={'changed':True})
            points = self.ctx.pins+self.pins(p)
            self.assertEqual(p.resolve('z').root,self.batch.items[0].estimate.root)
            m = replace(self.m,pins=points,roots=self.m.roots[:4],tip=p.head,policy_ids=self.m.policy_ids[:4])
        with Package.open(path) as p, self.assertRaisesRegex(ValueError,'conversion binding'):
            verify_preview(self.src,p,m,**(self.opts | dict(policy=tuple(zip(points,m.policy_ids)))))

    def test_stale_source_and_writable_handle(self):
        with Package.open(self.src.path,writable=True) as p:
            with self.assertRaisesRegex(ValueError,'read-only'):
                verify_preview(p,self.dst,self.m,**self.opts)
            with p.workspace(expected=p.head) as w:
                w.put('other',b'late')
        with self.assertRaisesRegex(ValueError,'stale'):
            self.check()
