# SPDX-License-Identifier: MIT
import unittest
from unittest.mock import patch

from ozma_sdk import ozmapack_plan_coverage as coverage
from ozma_sdk.ozmapack import CHUNK, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_history_plan_delta import history_plan_delta, history_plan_delta_maximum
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup
from test_ozmapack_layouts import MemoryPack


class MaximumDelta(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = cls.p = MemoryPack()
        cls.addClassCleanup(p.close)
        rows,pins = [],[]
        for start in (0,4096,8192):
            with p.workspace(expected=p.head) as w:
                leaves = []
                for i in range(start,min(start+4096,8193)):
                    raw = i.to_bytes(3,'big')
                    leaves.append(w._store(raw))
                    rows.append((_leaf(raw),LeafPlan(3,(str(i),))))
                if len(leaves) == 1:
                    rev = w.put('x',raw)
                else:
                    tree = w._store(None,[w._store(None,leaves[j:j+64]) for j in range(0,4096,64)])
                    rev = w._revision('x','native','bytes','{}',(*tree,2))
            pins.append(Pin(p.head,'x','native',rev))
        p.db.execute('PRAGMA query_only=ON')
        cls.pins = pins
        cls.before = rows[:4096]+[(rows[-1][0],LeafPlan(3,('gone','gone2')))]
        cls.after = [(rows[0][0],LeafPlan(3,('0',),(XorGroup('g',('a','b','p')),)))]+rows[1:]
        cls.opts = dict(scope='one',baseline_pins=[pins[0],pins[2]],current_pins=pins[:2],
                        baseline_entries=cls.before,union_entries=cls.after,max_blocks=8323,
                        max_edges=8320,max_memberships=12484,max_baseline_entries=4097,
                        max_baseline_locations=4098,max_baseline_piece_bytes=12294,
                        max_union_entries=8193,max_union_locations=8196,max_union_piece_bytes=24585,
                        max_staged_locations=4100,max_staged_bytes=12297)

    def delta(self,**kw):
        return history_plan_delta_maximum(self.p,self.p.id,**(self.opts | kw))

    def test_single_inventory_and_staged_attribution(self):
        with patch.object(coverage,'dependencies_large',wraps=coverage.dependencies_large) as walk:
            d = self.delta()
        self.assertEqual(walk.call_count,1)
        self.assertEqual((d.baseline_only.staged_bytes,d.shared.staged_bytes,d.added_only.staged_bytes),(3,6,12288))
        self.assertEqual((d.total.staged_locations,d.total.staged_bytes,d.total.net_bytes),(4100,12297,12291))
        self.assertEqual(set(d.source_only),{'gone','gone2'})
        self.assertEqual((d.history.shared.padding_bytes,len(d.retained),d.authority),(1,4096,'none'))
        with self.assertRaisesRegex(ValueError,'staged byte'):
            self.delta(max_staged_bytes=d.total.net_bytes)

    def test_all_explicit_caps(self):
        for field,limit in self.opts.items():
            if not field.startswith('max_'):
                continue
            with self.subTest(field=field),self.assertRaises(ValueError):
                self.delta(**{field:limit-1})
            with self.assertRaises(TypeError):
                history_plan_delta_maximum(self.p,self.p.id,**{k:v for k,v in self.opts.items() if k!=field})
        for field,limit in (('max_baseline_entries',32769),('max_union_locations',65537),
                            ('max_staged_locations',65537),('max_staged_bytes',65536*CHUNK+1),
                            ('max_baseline_piece_bytes',True),('max_union_entries',False)):
            with self.assertRaises(ValueError):
                self.delta(**{field:limit})

    def test_repeats_and_large_baseline(self):
        d = self.delta(baseline_entries=self.before+self.before[:1],max_baseline_entries=4098,
                       union_entries=self.after+self.after[:1],max_union_entries=8194)
        self.assertEqual(d.total,self.delta().total)
        self.assertEqual(d.baseline.references[self.before[0][0]],(0,4097))
        self.assertEqual(d.history.coverage.plan_entries[self.before[0][0]],(0,8193))
        same = self.delta(baseline_pins=self.pins,current_pins=self.pins[-1:],max_memberships=8324,
                          baseline_entries=self.after,max_baseline_entries=8193,max_baseline_locations=8196,
                          max_baseline_piece_bytes=24585,max_staged_bytes=0,max_staged_locations=0)
        self.assertEqual((len(same.retained),len(same.fresh),len(same.source_only)),(8196,0,0))

    def test_coverage_and_late_collisions(self):
        for kw in (dict(baseline_entries=self.before[:-1]),dict(union_entries=self.after[:-1]),
                   dict(baseline_entries=self.before[:-1]+[self.after[5000]]),
                   dict(union_entries=self.after[:-1]+self.after[1:2]),
                   dict(union_entries=self.after[:-1]+[(self.after[-1][0],LeafPlan(2,('8192',)))])):
            with self.assertRaisesRegex(ValueError,'coverage'):
                self.delta(**kw)
        for loc,reason in (('0','reused piece'),('gone','conflicting piece')):
            # A dropped baseline location belongs to the old digest, never a new one.
            rows = self.after.copy()
            rows[8191] = (rows[8191][0],LeafPlan(3,(loc,)))
            with self.assertRaisesRegex(ValueError,reason):
                self.delta(union_entries=rows)
        baseline = self.before[:-1]+[(self.before[-1][0],LeafPlan(3,groups=(XorGroup('g',('x','y','z')),)))]
        with self.assertRaisesRegex(ValueError,'conflicting piece'):
            self.delta(baseline_entries=baseline,max_baseline_locations=4099)

    def test_legacy_limits_and_equal_small_delta(self):
        common = dict(scope='one',baseline_pins=self.pins[-1:],current_pins=self.pins[-1:],
                      baseline_entries=self.before[-1:],union_entries=self.after[-1:],
                      max_blocks=1,max_edges=0,max_memberships=2,max_staged_bytes=3)
        prior = history_plan_delta(self.p,self.p.id,**common,max_entries=1,max_locations=2,max_piece_bytes=6)
        self.assertEqual(prior,self.delta(**common))
        with self.assertRaises(ValueError):
            history_plan_delta(self.p,self.p.id,**common,max_entries=8193,max_locations=2,max_piece_bytes=6)

    def test_repeated_large_baseline_empty_rotation(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('empty',b'')
            point = Pin(p.head,'empty','native',rev)
            opts = dict(scope='empty',baseline_pins=[point],current_pins=[point],
                        baseline_entries=[(_leaf(b''),LeafPlan(0,('old',)))]*8193,
                        union_entries=[(_leaf(b''),LeafPlan(0,('new',)))],
                        max_blocks=1,max_edges=0,max_memberships=2,max_baseline_entries=8193,
                        max_baseline_locations=1,max_baseline_piece_bytes=0,max_union_entries=1,
                        max_union_locations=1,max_union_piece_bytes=0,max_staged_bytes=0)
            d = history_plan_delta_maximum(p,p.id,**opts,max_staged_locations=1)
            self.assertEqual((d.total.staged_locations,d.total.removed_locations,d.total.net_bytes),(1,1,0))
            with self.assertRaisesRegex(ValueError,'staged location'):
                history_plan_delta_maximum(p,p.id,**opts,max_staged_locations=0)
