# SPDX-License-Identifier: MIT
import shutil
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk import ozmapack_verified_comparison as api
from ozma_sdk.ozmapack import Package, _leaf
from ozma_sdk.ozmapack_batch_comparison import Context, Costs, Measurement
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from ozma_sdk.ozmapack_batch_relayout import estimate_batch_relayout
from ozma_sdk.ozmapack_preview_identity import PreviewManifest
from ozma_sdk.ozmapack_reader import LeafPlan


class Verified(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)/'base'
        with Package.create(path, package_id='example') as p:
            with p.workspace(expected=p.head) as w:
                for key in ('x','y'):
                    w.put(key,b'odd')
            def pins(p):
                return tuple(Pin(p.head,k,'native',p.resolve(k).revision) for k in ('x','y'))
            old = pins(p)
        self.source = self.open(path)
        self.ctx = Context('example',old[0].generation,old,'1'*64,'2'*64,'3'*64,'4'*64,0)
        self.base = ((_leaf(b'odd'), LeafPlan(3, ('copy',))),)
        self.options = []
        self.previews = []
        # Symmetric binding choices produce identical costs and different tips.
        for layout in (('stream','paged'),('paged','stream')):
            dst = path.parent/layout[0]
            shutil.copyfile(path,dst)
            with Package.open(dst,writable=True) as p:
                item = old[layout.index('paged')]
                with p.workspace(expected=p.head) as w:
                    w.relayout(item.resource, layout='paged', expected=item.revision, max_bytes=3)
                points = old+pins(p)
                with p.workspace(expected=p.head) as w:
                    w.patch(item.resource,0,b'X',expected=p.resolve(item.resource).revision)
                points += pins(p)
                inv = dependencies(p,points)
                ids = tuple(str(i)*64 for i in range(6))
                manifest = PreviewManifest(self.ctx,layout,p.head,points,inv.roots,ids)
            retained = sum(b.block_bytes for b in inv.blocks.values())
            m = Measurement(self.ctx,layout,inv.roots[2:4],Costs(retained,1,3,1,3,0))
            entries = self.base + ((_leaf(b'Xdd'), LeafPlan(3,('fresh',))),)
            self.options.append(api.TrustedOption(manifest,m,entries))
            self.previews.append(api.Preview(self.open(dst),m,tuple(zip(points,ids))))
        b = estimate_batch_relayout(self.source,'example',tuple(zip(old,layout)),expected_head=self.ctx.head,
                                    max_bytes=64,max_blocks=64,max_operations=64,max_new_bytes=4096)
        self.trusted = api.TrustedSelection('s',self.base,tuple(self.options))
        self.opts = dict(selection=self.trusted, previews=tuple(self.previews), scope='s', baseline=self.base,
                         ceilings={}, max_staging=3, max_final=6, max_positions=34,
                         max_bytes=4*b.logical_bytes,max_blocks=4*b.output_blocks,
                         max_operations=4*b.operations,max_new_bytes=4*b.new_bytes,
                         max_inventory_blocks=5*len(inv.blocks),max_edges=5*sum(len(v.children) for v in inv.blocks.values()),
                         max_memberships=5*sum(len(v.references) for v in inv.blocks.values()),
                         max_entries=10,max_locations=10,max_piece_bytes=30)

    def open(self,path):
        p = Package.open(path)
        self.addCleanup(p.close)
        p.db.execute('PRAGMA query_only=ON')
        return p

    def compare(self,**changes):
        return api.compare_verified(self.source,self.ctx,**(self.opts | changes))

    def test_comparison_payload_does_not_certify_staged_parity(self):
        from ozma_sdk.ozmapack_encode import prepare_leaf
        from ozma_sdk.ozmapack_plan_scrub import scrub_plans
        from ozma_sdk.ozmapack_readback import PieceReadback
        from ozma_sdk.ozmapack_reader import Unavailable, XorGroup, leaf_reader

        old, new = _leaf(b'odd'), _leaf(b'Xdd')
        originals = {old:b'odd', new:b'Xdd'}
        entries = self.base + ((new, LeafPlan(3, groups=(XorGroup('g', ('a','b','p')),))),)
        options = tuple(replace(t, entries=entries) for t in self.options)
        result = self.compare(selection=replace(self.trusted, options=options), max_staging=6,
                              max_final=9, max_locations=20, max_piece_bytes=45)
        self.assertEqual(result.authority, 'none')
        self.assertEqual([(r.staging,r.final) for r in result.rows], [(6,9)]*2)
        for option, view, row in zip(options, self.previews, result.rows):
            # Explicit fixture setup; retain the old copy, stage only the new group.
            pieces = {'copy':b'odd'}
            fresh = prepare_leaf(new, originals[new], plan=entries[1][1])
            self.assertEqual(sum(map(len, fresh.values())), row.staging)
            pieces.update(fresh)
            self.assertEqual(sum(map(len, pieces.values())), row.final)
            stages = {loc:'attempt-'+loc for loc in pieces}
            pieces['p'] = b'xx'
            read = leaf_reader(authorize=originals.__contains__, plan=dict(entries).__getitem__,
                               fetch=lambda loc,n: pieces[loc])
            self.assertEqual(read(new), b'Xdd')
            def observe(loc, n):
                if loc == 'copy':
                    raise Unavailable()
                return PieceReadback(new, loc, stages[loc], pieces[loc])
            check = scrub_plans(view.pack, self.ctx.package_id, option.manifest.pins, entries,
                scope='s', stages=stages, authorize=originals.__contains__, original=lambda k,n: originals[k],
                authorize_target=lambda k,loc,s: stages[loc] == s,
                readback=observe,
                max_reads=6, max_bytes=15)
            self.assertFalse(check.all_matched)
            self.assertEqual(check.target_bytes, row.final)
            self.assertEqual(check.unconfirmed, ('copy','p'))

    def test_ties_exclusions_and_fresh_work(self):
        with patch.object(api,'history_plan_delta',wraps=api.history_plan_delta) as delta, \
                patch.object(api,'verify_preview',wraps=api.verify_preview) as verify:
            ok = self.compare()
            self.assertEqual((ok.outcome,ok.authority),('complete','none'),ok.reason)
            self.assertEqual(ok.frontier,ok.rows)
            self.assertEqual(len(ok.rows),2)
            no = self.compare(ceilings={'cold_calls':0},max_staging=2,max_final=5)
            self.assertEqual((no.outcome,no.frontier),('infeasible',()))
            self.assertEqual([r.excluded_by for r in no.rows],[('cold_calls','staging','final')]*2)
            self.assertEqual((delta.call_count,verify.call_count),(4,4))

    def test_incomplete_never_leaks_rows(self):
        first,last = self.previews
        changes = [dict(previews=(first,)), dict(previews=(last,)), dict(previews=(first,replace(last,policy=None))),
                   dict(previews=(first,replace(last,measurement=replace(last.measurement,costs=None))))]
        for name in ('max_positions','max_bytes','max_blocks','max_operations','max_new_bytes','max_edges','max_inventory_blocks',
                     'max_memberships','max_entries','max_locations','max_piece_bytes'):
            changes.append({name:self.opts[name]-1})
        for change in changes:
            with self.subTest(name=list(change)):
                r = self.compare(**change)
                self.assertEqual((r.outcome,r.rows,r.frontier),('incomplete',(),()))

    def test_identity_and_limits(self):
        first,last = self.previews
        m = first.measurement
        wrong = replace(m,context=replace(self.ctx,permissions='0'*64))
        for v in (replace(first,pack=last.pack), replace(first,policy=first.policy[:-1]),
                  replace(first,policy=first.policy[::-1]), replace(first,measurement=wrong),
                  replace(first,measurement=replace(m,costs=replace(m.costs,cold_bytes=4,warm_bytes=4)))):
            with self.subTest(v=v), self.assertRaises(ValueError):
                self.compare(previews=(v,last))
        for change in (dict(scope='other'),dict(baseline=((_leaf(b'odd'),LeafPlan(3,('other',))),)),
                       dict(max_staging=True),dict(max_final=-1),dict(max_bytes=257<<20),
                       dict(max_positions=16385),dict(previews=(first,object()))):
            with self.assertRaises(ValueError):
                self.compare(**change)
        with self.assertRaises(TypeError):
            self.compare(deltas=())

    def test_source_and_union_coverage(self):
        first,last = self.options
        wrong = last.entries[1:]
        with self.assertRaisesRegex(ValueError,'source baseline'):
            self.compare(selection=replace(self.trusted,baseline=wrong),baseline=wrong)
        with self.assertRaisesRegex(ValueError,'exact plan coverage'):
            self.compare(selection=replace(self.trusted,options=(first,replace(last,entries=wrong))))
        with self.assertRaisesRegex(ValueError,'identity mismatch'):
            self.compare(previews=tuple(reversed(self.previews)))

    def test_recheck_earlier_preview(self):
        first,last = self.previews
        original = api.history_plan_delta
        def during(pack,*args,**kw):
            if pack is last.pack:
                with Package.open(first.pack.path,writable=True) as writer:
                    with writer.workspace(expected=writer.head) as w:
                        w.put('late',b'late')
            return original(pack,*args,**kw)
        with patch.object(api,'history_plan_delta',side_effect=during), self.assertRaisesRegex(ValueError,'stale'):
            self.compare()
