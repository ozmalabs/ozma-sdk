# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_batch_comparison as api
from ozma_sdk.ozmapack_batch_relayout import estimate_batch_relayout
from ozma_sdk.ozmapack_dependencies import Pin
from test_ozmapack_layouts import MemoryPack


LIMITS = dict(max_bytes=128*1024**2, max_blocks=32768, max_operations=262144, max_new_bytes=128*1024**2)


def fixture(p):
    with p.workspace(expected=p.head) as w:
        revs = [w.put('x', b'abc'*3000, rep=name) for name in ('a', 'b')]
    pins = tuple(Pin(p.head, 'x', name, rev) for name, rev in zip(('a', 'b'), revs))
    context = api.Context(p.id, p.head, pins, '1'*64, '2'*64, '3'*64, '4'*64, 8192)
    choices = [('stream', 'paged'), ('paged', 'stream'), ('grouped', 'grouped')]
    rows = []
    for i, layouts in enumerate(choices):
        b = estimate_batch_relayout(p, p.id, tuple(zip(pins, layouts)), expected_head=p.head, **LIMITS)
        roots = tuple(item.estimate.root for item in b.items)
        rows.append(api.Measurement(context, layouts, roots, api.Costs(50000+(i==2), 3, 9000, 2, 6000, 4096)))
    return context, choices, rows


class BatchComparisonTests(unittest.TestCase):
    def setUp(self):
        self.p = self.enterContext(MemoryPack())
        self.c, self.choices, self.rows = fixture(self.p)

    def compare(self, **changes):
        opts = dict(alternatives=self.choices, measurements=self.rows, ceilings={}, **LIMITS)
        return api.compare_batches(self.p, self.c, **(opts | changes))

    def test_equal_costs_and_exclusions(self):
        result = self.compare(measurements=self.rows[::-1], ceilings={'retained':50000})
        self.assertEqual(result.outcome, 'complete')
        self.assertEqual(result.authority, 'none')
        self.assertEqual([x.measurement for x in result.frontier], self.rows[:2])
        self.assertEqual(result.rows[2].excluded_by, ('retained',))
        self.assertEqual(self.compare().frontier, result.frontier)
        reverse = self.compare(alternatives=self.choices[::-1])
        self.assertEqual(reverse.frontier, result.frontier[::-1])
        empty = self.compare(ceilings={'cold_calls':2, 'peak':4095})
        self.assertEqual((empty.outcome, empty.frontier), ('infeasible', ()))
        self.assertTrue(all(x.excluded_by == ('cold_calls', 'peak') for x in empty.rows))
        tradeoff = replace(self.rows[2], costs=replace(self.rows[2].costs, peak=3000))
        self.assertEqual(len(self.compare(measurements=self.rows[:2]+[tradeoff]).frontier), 3)
        # One avoided provider call saved 3000 bytes; the entire leaf had to fit.
        impossible = replace(tradeoff, costs=replace(tradeoff.costs, peak=2999))
        with self.assertRaisesRegex(ValueError, 'inconsistent measured traffic'):
            self.compare(measurements=self.rows[:2]+[impossible])

    def test_incomplete_and_exact_aggregate_limits(self):
        for obs in (self.rows[:-1], self.rows[:2]+[replace(self.rows[2], costs=None)]):
            r = self.compare(measurements=obs, ceilings={'peak':0})
            self.assertEqual((r.outcome, r.frontier, r.rows), ('incomplete', (), ()))
        full = self.compare()
        exact = {k:sum(getattr(r.estimate, field) for r in full.rows) for k,field in
                 zip(LIMITS, ('logical_bytes','output_blocks','operations','new_bytes'))}
        self.assertEqual(self.compare(**exact), full)
        for field,n in exact.items():
            result = self.compare(**(exact | {field:n-1}))
            self.assertEqual((result.outcome, result.rows, result.frontier), ('incomplete', (), ()))
            for bad in (True, -1, LIMITS[field]+1):
                with self.assertRaises(ValueError):
                    self.compare(**{field:bad})

    def test_identity_duplicates_and_counts(self):
        c, m = self.c, self.rows[0]
        for attr, bad in [('package_id','other'),('head','0'*64),('pins',c.pins[::-1]),('capacity',1),
                          ('trace','0'*64),('permissions','0'*64),('protection','0'*64),('cache','0'*64)]:
            with self.subTest(attr=attr), self.assertRaises(ValueError):
                self.compare(measurements=[replace(m, context=replace(c, **{attr:bad}))])
        for bad in (replace(m, roots=m.roots[::-1]), replace(m, layouts=('stream','stream')),
                    replace(m, costs=replace(m.costs, peak=8193)), replace(m, costs=replace(m.costs, retained=1)),
                    replace(m, costs=replace(m.costs, cold_bytes=True)), replace(m, costs=replace(m.costs, warm_calls=4))):
            with self.assertRaises(ValueError):
                self.compare(measurements=[bad])
        for opts in (dict(alternatives=[]), dict(alternatives=self.choices*2), dict(measurements=[m,m]),
                     dict(ceilings={'score':1}), dict(ceilings={'peak':False}), dict(alternatives=[('paged',)])):
            with self.assertRaises(ValueError):
                self.compare(**opts)
        self.c = replace(c, pins=(c.pins[0],)*2)
        with self.assertRaisesRegex(ValueError, 'duplicate binding'):
            self.compare(measurements=[])

    def test_catalog_drift(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'pack'
                with Package.create(path, alignment=alignment) as p:
                    c, layouts, obs = fixture(p)
                    def race(*a, **kw):
                        result = estimate_batch_relayout(*a, **kw)
                        with Package.open(path, writable=True) as other:
                            with other.workspace(expected=c.head) as w:
                                w.put('other', b'changed')
                        return result
                    with patch.object(api, 'estimate_batch_relayout', race), self.assertRaisesRegex(ValueError, 'stale'):
                        api.compare_batches(p, c, alternatives=layouts, measurements=obs, ceilings={}, **LIMITS)
