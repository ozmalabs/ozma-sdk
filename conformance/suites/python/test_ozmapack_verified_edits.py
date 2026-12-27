# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import ozmapack_verified_cache as api
from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_batch_comparison import Context, Costs, Measurement
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from ozma_sdk.ozmapack_preview_identity import PreviewManifest
from ozma_sdk.ozmapack_reader import LeafPlan
from ozma_sdk.ozmapack_verified_comparison import Preview, TrustedSelection, TrustedOption
import test_ozmapack_verified_cache as joint


class VerifiedEdits(unittest.TestCase):
    def setUp(self):
        f = joint.Joint()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.source, self.opts = f.src, f.kw
        self.opts.update(request_sizes=(1,), max_edit_bytes=4096,
                         edit_budget=api.EditBudget(2,2,8,100,10000,100,100),
                         confirm=lambda c,t,v,s: s == (1,))

    def run_matrix(self, **kw):
        return api.compare_verified_cache_edits(self.source, **(self.opts | kw))

    def test_unchanged_conversion_and_no_committed_edits(self):
        # A repeated conversion group is mandatory even when there is no new generation.
        c = self.opts['contexts'][0]
        pts = c.pins * 2
        ids = ('7'*64,) * len(pts)
        roots = tuple(self.source.resolve(p.resource, p.representation).root for p in pts)
        manifest = PreviewManifest(c, ('stream', 'stream'), c.head, pts, roots, ids)
        sample = Measurement(c, manifest.layouts, roots[2:], Costs(3, 1, 3, 1, 3, 0))
        base = self.opts['baseline']
        option = TrustedOption(manifest, sample, base)
        path = copyfile(self.source.path, self.source.path.parent/'unchanged')
        preview = Preview(self.enterContext(Package.open(path)), sample, tuple(zip(pts, ids)))
        result = self.run_matrix(contexts=(c,), selections=(TrustedSelection('s', base, (option,)),),
                                 previews=((preview,),), request_sizes=(), max_edit_bytes=0,
                                 edit_budget=api.EditBudget(0, 0, 2, 1, 3, 0, 2),
                                 confirm=lambda ctx,t,v,s: (ctx,t,v,s) == (c,option,preview,()))
        self.assertEqual(result.outcome, 'complete')
        edits = result.frontier[0].edits
        self.assertEqual((edits.base_head, edits.head, edits.steps), (c.head, c.head, ()))
        self.assertEqual((edits.added_bytes, edits.retained_bytes), (0, 3))


    def test_shared_measurements_and_complete_ties(self):
        with patch.object(api, 'measure_edit_costs', wraps=api.measure_edit_costs) as calls:
            result = self.run_matrix()
        self.assertEqual(calls.call_count, 2)
        self.assertEqual(result.ties, (result.rows,))
        self.assertIs(result.rows[0].edits, result.rows[2].edits)
        for i,row in enumerate(result.rows):
            manifest = self.opts['selections'][i//2].options[i%2].manifest
            self.assertEqual((row.edits.base_head,row.edits.head), (manifest.pins[2].generation,manifest.tip))
            self.assertEqual(row.axes[-1],row.edits.added_bytes)
            self.assertEqual(len(row.axes),9)
        low = self.run_matrix(max_edit_bytes=result.rows[0].edits.added_bytes-1, max_final=0)
        self.assertEqual((low.outcome,low.frontier,low.ties),('infeasible',(),()))
        self.assertTrue(all(r.excluded_by==('final','edit') for r in low.rows))

    def test_missing_short_invalid_or_revoked(self):
        budget = self.opts['edit_budget']
        for key in vars(budget):
            with self.subTest(key=key):
                low = self.run_matrix(edit_budget=replace(budget,**{key:1}))
                self.assertEqual((low.outcome,low.rows,low.frontier,low.ties),('incomplete',(),(),()))
                with self.assertRaises(ValueError):
                    self.run_matrix(edit_budget=replace(budget,**{key:True}))
        for values in (None,(),(None,)):
            self.assertEqual(self.run_matrix(request_sizes=values,confirm=lambda *_:True).outcome,'incomplete')
        with self.assertRaises(ValueError):
            self.run_matrix(request_sizes=(1,2),confirm=lambda *_:True)
        with self.assertRaises(PermissionError):
            self.run_matrix(request_sizes=(2,))
        with self.assertRaises(TypeError):
            self.run_matrix(edits=())
        answers = iter([True]*7+[False])
        with self.assertRaises(PermissionError):
            self.run_matrix(max_edit_bytes=0,confirm=lambda *_:next(answers))
        with self.assertRaises(ValueError):
            first,second = self.opts['previews']
            self.run_matrix(previews=(first,second[::-1]))

    def test_drift_after_edit_measurement_and_missing_preview(self):
        original = api.measure_edit_costs
        def drift(*args, **kw):
            result = original(*args, **kw)
            with Package.open(args[0].path, writable=True) as changed:
                with changed.workspace(expected=changed.head) as w:
                    w.put('other', b'changed')
            return result
        with patch.object(api, 'measure_edit_costs', wraps=original) as calls:
            result = self.run_matrix(previews=self.opts['previews'][:1])
            self.assertEqual((result.outcome,result.rows,result.ties), ('incomplete',(),()))
            calls.assert_not_called()
        with patch.object(api, 'measure_edit_costs', drift), self.assertRaisesRegex(ValueError,'stale|changed'):
            self.run_matrix()

    def test_edit_axis_rescues_dominated_paged_competitor(self):
        # The stream option retains less overall; paging edits a smaller leaf.
        root = Path(self.enterContext(TemporaryDirectory()))
        def pins(p):
            return tuple(Pin(p.head,k,'native',p.resolve(k).revision) for k in ('x','y'))
        with Package.create(root/'base',package_id='test') as p:
            with p.workspace(expected=p.head) as w:
                w.put('x',b'a'*8192)
                w.put('y',b'z')
            base = pins(p)
        source = self.enterContext(Package.open(root/'base'))
        c = Context('test',source.head,base,'1'*64,'2'*64,'3'*64,'4'*64,0)
        def plans(inv):
            return tuple((k,LeafPlan(b.logical_bytes,(k,))) for k,b in inv.blocks.items() if not b.height)
        baseline = plans(dependencies(source,base))
        options,views = [],[]
        for mode in ('stream','paged'):
            path = copyfile(root/'base',root/mode)
            with Package.open(path,writable=True) as p:
                if mode=='paged':
                    with p.workspace(expected=p.head) as w:
                        w.relayout('x',layout=mode,expected=base[0].revision,max_bytes=8192)
                points = base+pins(p)
                with p.workspace(expected=p.head) as w:
                    w.patch('x',0,b'X',expected=points[2].revision)
                points += pins(p)
            p = self.enterContext(Package.open(path))
            inv = dependencies(p,points)
            ids = ('9'*64,)*6
            manifest = PreviewManifest(c,(mode,'stream'),p.head,points,inv.roots,ids)
            costs = Costs(sum(v.block_bytes for v in inv.blocks.values()),1,1,1,1,0)
            sample = Measurement(c,manifest.layouts,inv.roots[2:4],costs)
            options.append(TrustedOption(manifest,sample,plans(inv)))
            views.append(Preview(p,sample,tuple(zip(points,ids))))
        kw = dict(contexts=(c,),selections=(TrustedSelection('s',baseline,tuple(options)),),
                  previews=(tuple(views),),baseline=baseline,scope='s',ceilings={},confirm=lambda *_:True,
                  max_staging=65536,max_final=65536,max_positions=100,max_bytes=100000,max_blocks=128,
                  max_operations=500,max_new_bytes=100000,max_inventory_blocks=128,max_edges=128,
                  max_memberships=512,max_entries=128,max_locations=128,max_piece_bytes=500000)
        old = api.compare_verified_cache(source,**kw)
        self.assertEqual(old.frontier,old.rows[:1])
        kw.update(request_sizes=(1,),edit_budget=api.EditBudget(2,2,8,128,100000,128,512))
        result = api.compare_verified_cache_edits(source,max_edit_bytes=8192,**kw)
        self.assertEqual(result.frontier,result.rows)
        self.assertLess(result.rows[1].edits.added_bytes,8192)
        low = api.compare_verified_cache_edits(source,max_edit_bytes=8191,**kw)
        self.assertEqual(low.frontier,low.rows[1:])
