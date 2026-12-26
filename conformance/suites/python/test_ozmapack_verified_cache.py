# SPDX-License-Identifier: MIT
from dataclasses import replace
import unittest
from unittest.mock import patch

from ozma_sdk import ozmapack_verified_comparison as protected
from ozma_sdk.ozmapack_verified_cache import compare_verified_cache
import test_ozmapack_verified_comparison as fixture


class Joint(unittest.TestCase):
    def setUp(self):
        f = fixture.Verified()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.src = f.source
        ctx = replace(f.ctx,cache='9'*64)
        opts = tuple(replace(t,manifest=replace(t.manifest,context=ctx),
                             measurement=replace(t.measurement,context=ctx)) for t in f.options)
        views = tuple(replace(v,measurement=replace(v.measurement,context=ctx)) for v in f.previews)
        self.kw = dict(f.opts)
        del self.kw['selection']
        for k in ('max_bytes','max_blocks','max_operations','max_new_bytes'):
            self.kw[k] = 3*self.kw[k]//2
        self.kw.update(contexts=(f.ctx,ctx), selections=(f.trusted,replace(f.trusted,options=opts)),
                       previews=(tuple(f.previews),views), max_positions=50, confirm=lambda c,t,v: True)

    def compare(self,**opts):
        return compare_verified_cache(self.src,**(self.kw | opts))

    def test_all_rows_even_when_excluded(self):
        with patch.object(protected,'history_plan_delta',wraps=protected.history_plan_delta) as calls:
            r = self.compare()
            self.assertEqual((r.outcome,len(r.rows),r.ties,r.authority),('complete',4,(r.rows,),'none'))
            self.assertEqual(calls.call_count,2)
            r = self.compare(ceilings={'warm_calls':0},max_staging=2,max_final=5)
            self.assertEqual((r.outcome,r.frontier,r.ties),('infeasible',(),()))
            self.assertEqual([v.excluded_by for v in r.rows],[('warm_calls','staging','final')]*4)
            self.assertEqual(calls.call_count,4)

    def test_only_later_cache_context_fits(self):
        contexts = tuple(replace(c, capacity=3) for c in self.kw['contexts'])
        selections, previews = [], []
        for i, (c, s, views) in enumerate(zip(contexts, self.kw['selections'], self.kw['previews'])):
            options, observed = [], []
            for option, view in zip(s.options, views):
                costs = option.measurement.costs
                if i:
                    costs = replace(costs, warm_calls=0, warm_bytes=0, peak=3)
                sample = replace(option.measurement, context=c, costs=costs)
                options.append(replace(option, manifest=replace(option.manifest, context=c), measurement=sample))
                observed.append(replace(view, measurement=sample))
            selections.append(replace(s, options=tuple(options)))
            previews.append(tuple(observed))
        result = self.compare(contexts=contexts, selections=tuple(selections), previews=tuple(previews),
                              ceilings={'warm_calls': 0})
        self.assertEqual(result.outcome, 'complete')
        self.assertEqual([r.excluded_by for r in result.rows], [('warm_calls',)] * 2 + [(), ()])
        self.assertEqual(result.frontier, result.rows[2:])
        self.assertEqual(result.ties, (result.frontier,))

    def test_checked_execution_needs_fresh_approval_and_matches_preview_prefix(self):
        from shutil import copyfile
        from ozma_sdk.ozmapack_checked_batch import checked_batch_relayout

        option = self.kw['selections'][1].options[0]
        m = option.manifest
        c = m.context
        requests = tuple(zip(c.pins, m.layouts))
        result = self.compare()
        row = result.rows[2]
        self.assertEqual(row.batch.measurement, option.measurement)
        self.assertEqual(result.authority, 'none')
        dst = copyfile(self.src.path, self.src.path.parent/'execute')
        with fixture.Package.open(dst, writable=True) as p:
            def execute(approve):
                return checked_batch_relayout(p, c.package_id, requests, expected_head=c.head,
                    authorize=approve, max_bytes=64, max_blocks=64, max_operations=64, max_new_bytes=4096)
            answers = iter((True, False))
            with self.assertRaises(PermissionError):
                execute(lambda *_: next(answers))
            self.assertEqual(p.head, c.head)
            checked = execute(lambda *args: args == (c.package_id, c.head, requests))
            self.assertEqual(checked.estimate, row.batch.estimate)
            self.assertEqual(checked.pins, m.pins[2:4])
            self.assertNotEqual(checked.head, row.tip)
            with self.assertRaisesRegex(ValueError, 'stale generation'):
                execute(lambda *_: True)

    def test_incomplete_or_invalid(self):
        for k in self.kw:
            if k.startswith('max_') and k not in ('max_staging','max_final'):
                with self.subTest(limit=k):
                    r = self.compare(**{k:self.kw[k]-1})
                    self.assertEqual((r.outcome,r.rows,r.frontier,r.ties),('incomplete',(),(),()))
        first,second = self.kw['previews']
        self.assertEqual(self.compare(previews=(first,)).outcome,'incomplete')
        self.assertEqual(self.compare(previews=(first,second[:-1])).outcome,'incomplete')
        a,b = second
        for v in (replace(b,pack=a.pack),replace(b,policy=b.policy[::-1]),first[1]):
            with self.assertRaises(ValueError):
                self.compare(previews=(first,(a,v)))
        with self.assertRaises(ValueError):
            self.compare(max_bytes=(128<<20)+1)
        with self.assertRaises(TypeError):
            self.compare(deltas=())

    def test_last_grant_required_even_for_excluded_row(self):
        answers = iter([True]*7+[False])
        with self.assertRaises(PermissionError):
            self.compare(max_final=0,confirm=lambda *_:next(answers))

    def test_unpruned_dominated_row(self):
        # First layout has better traffic but must stage an extra replica.
        first = self.kw['selections'][0].options[0]
        old,(key,leaf) = first.entries
        bigger = (old,(key,replace(leaf,copies=('fresh','extra'))))
        selections,previews = [],[]
        for s,(v,w) in zip(self.kw['selections'],self.kw['previews']):
            a,b = s.options
            slower = replace(b.measurement,costs=replace(b.measurement.costs,cold_bytes=4,warm_bytes=4))
            selections.append(replace(s,options=(replace(a,entries=bigger),replace(b,measurement=slower))))
            previews.append((v,replace(w,measurement=slower)))
        r = self.compare(selections=tuple(selections),previews=tuple(previews),max_final=9,
                         max_piece_bytes=45,max_locations=15)
        self.assertEqual([v.excluded_by for v in r.rows],[('staging',),(),('staging',),()])
        self.assertEqual(r.frontier,(r.rows[1],r.rows[3]))
        self.assertEqual(r.ties,(r.frontier,))

    def test_detect_drift_during_last_confirmation(self):
        count = 0
        def confirm(c,t,v):
            nonlocal count
            count += 1
            if count == 8:
                with fixture.Package.open(self.kw['previews'][0][0].pack.path,writable=True) as writer:
                    with writer.workspace(expected=writer.head) as w:
                        w.put('late',b'late')
            return True
        with self.assertRaisesRegex(ValueError,'stale'):
            self.compare(confirm=confirm)
        self.assertEqual(count,8)
