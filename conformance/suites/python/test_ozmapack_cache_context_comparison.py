# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_cache_context_comparison as api
from ozma_sdk.ozmapack_batch_comparison import Context, Costs, Measurement
from ozma_sdk.ozmapack_dependencies import Pin, dependencies


LIMITS = dict(max_bytes=128*1024**2, max_blocks=32768, max_operations=262144, max_new_bytes=128*1024**2)


class CacheContextComparisonTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        data = b'a' * 8192 + b'z'
        with Package.create(root/'base', package_id='test') as p:
            with p.workspace(expected=p.head) as w:
                revision = w.put('r', data, layout='stream')
            pin = Pin(p.head, 'r', 'native', revision)
        self.p = self.enterContext(Package.open(root/'base'))
        a = Context(self.p.id, self.p.head, (pin,), '1'*64, '2'*64, '3'*64, '4'*64, 4096)
        self.contexts = (a, replace(a, cache='5'*64))
        self.choices = (('stream',), ('paged',))
        rows = [[], []]
        for choice in self.choices:
            local, thin = root/choice[0], root/(choice[0] + '-thin')
            local.write_bytes((root/'base').read_bytes())
            pool = {}
            with Package.open(local, writable=True) as p:
                if choice == ('paged',):
                    with p.workspace(expected=p.head) as w:
                        w.relayout('r', layout='paged', expected=revision, max_bytes=len(data))
                item = p.resolve('r')
                roots = (item.root,)
                current = Pin(p.head, 'r', 'native', item.revision)
                retained = sum(b.block_bytes for b in dependencies(p, (pin, current)).blocks.values())
                p.thin(thin, publish=pool.__setitem__)
            calls = []

            def fetch(key):
                calls.append(len(pool[key]))
                return pool[key]

            with Package.open(thin, blocks=fetch) as p:
                self.assertEqual(p.resolve('r').read(0, len(data)), data)
            cold = len(calls), sum(calls)
            for i, context in enumerate(self.contexts):
                with Package.open(thin, blocks=fetch) as p:
                    opts = dict(partitions={'one':4096}, claims=tuple((k, 'one') for k in pool)) if i else {}
                    p.enable_block_cache(max_bytes=4096, authorize=pool.__contains__, admit=lambda k,n: True, **opts)
                    for _ in range(2):
                        calls.clear()
                        self.assertEqual(p.resolve('r').read(0, len(data)), data)
                    costs = Costs(retained, *cold, len(calls), sum(calls), p.block_cache_peak_bytes())
                    if choice == ('paged',):
                        self.assertEqual((costs.peak, p.block_cache_info()['resident_bytes']), (4096, 1))
                    rows[i].append(Measurement(context, choice, roots, costs))
        self.x, self.y = (api.Trial(c, tuple(r)) for c, r in zip(self.contexts, rows))

    def compare(self, **changes):
        opts = dict(contexts=self.contexts, alternatives=self.choices, trials=(self.y, self.x), ceilings={}, **LIMITS)
        return api.compare_cache_contexts(self.p, **(opts | changes))

    def test_measured_peak_exclusions_and_equal_cost_ties(self):
        result = self.compare(ceilings={'warm_bytes':4097, 'peak':4096})
        self.assertEqual((result.outcome, result.authority), ('complete', 'none'))
        self.assertEqual(tuple(r.measurement for r in result.rows), self.x.measurements + self.y.measurements)
        self.assertEqual(result.frontier, result.rows[1::2])
        self.assertEqual(result.ties, (result.frontier,))
        unrestricted = self.compare()
        self.assertEqual(unrestricted.ties, (unrestricted.rows[::2], unrestricted.rows[1::2]))
        empty = self.compare(ceilings={'warm_bytes':4097, 'peak':4095})
        self.assertEqual((empty.outcome, empty.frontier, empty.ties), ('infeasible', (), ()))
        self.assertEqual([r.excluded_by for r in empty.rows], [('warm_bytes',), ('peak',)] * 2)
        first, last = self.y.measurements
        low = replace(last, costs=replace(last.costs, peak=1))
        with self.assertRaisesRegex(ValueError, 'inconsistent measured traffic'):
            self.compare(trials=(self.x, replace(self.y, measurements=(first, low))))

    def test_once_reuses_only_estimates_and_validates_later_traffic(self):
        a, b = self.y.measurements
        uncached = replace(b, costs=replace(b.costs, warm_calls=b.costs.cold_calls,
                                           warm_bytes=b.costs.cold_bytes, peak=0))
        second = replace(self.y, measurements=(a, uncached))
        opts = dict(trials=(second, self.x), ceilings={'warm_bytes': 4097})
        full = self.compare(**opts)
        limits = {k: sum(getattr(r.estimate, f) for r in full.rows[:2]) for k, f in
                  zip(LIMITS, ('logical_bytes', 'output_blocks', 'operations', 'new_bytes'))}
        def once(**changes):
            return api.compare_cache_contexts_once(self.p, contexts=self.contexts,
                alternatives=self.choices, **(opts | limits | changes))
        self.assertEqual(self.compare(**opts, **limits).outcome, 'incomplete')
        with patch.object(api, 'compare_batches', wraps=api.compare_batches) as calls:
            self.assertEqual(once(), full)
            self.assertEqual(calls.call_count, 1)
        self.assertEqual(full.frontier, (full.rows[1],))
        for key, value in limits.items():
            partial = once(**{key: value-1})
            self.assertEqual((partial.outcome, partial.rows, partial.frontier), ('incomplete', (), ()))
        invalid = replace(b, costs=replace(b.costs, peak=1))
        with self.assertRaisesRegex(ValueError, 'inconsistent measured traffic'):
            once(trials=(self.x, replace(self.y, measurements=(a, invalid))))

    def test_exact_aggregate_and_later_exhaustion(self):
        options = dict(ceilings={'warm_calls':0})  # even excluded rows consume traversal budgets
        full = self.compare(**options)
        exact = {k:sum(getattr(r.estimate, f) for r in full.rows) for k, f in
                 zip(LIMITS, ('logical_bytes', 'output_blocks', 'operations', 'new_bytes'))}
        self.assertEqual(self.compare(**options, **exact), full)
        for key, n in exact.items():
            with self.subTest(key=key), patch.object(api, 'compare_batches', wraps=api.compare_batches) as calls:
                r = self.compare(**options, **(exact | {key:n-1}))
                self.assertEqual(calls.call_count, 2)
                self.assertEqual(calls.call_args.kwargs[key], n//2-1)
                self.assertEqual((r.outcome, r.rows, r.frontier, r.ties), ('incomplete', (), (), ()))
            with self.assertRaises(ValueError):
                self.compare(**{key:LIMITS[key]+1})

    def test_missing_and_mixed_evidence(self):
        a, b = self.y.measurements
        for trials in ((self.x,), (self.x, replace(self.y, measurements=(a,))),
                       (self.x, replace(self.y, measurements=(a, replace(b, costs=None))))):
            r = self.compare(trials=trials)
            self.assertEqual((r.outcome, r.rows, r.frontier), ('incomplete', (), ()))
        for rows in ((b, a), (a, a), (a, self.x.measurements[1]),
                     (a, replace(b, roots=('f'*64,))),
                     (a, replace(b, costs=replace(b.costs, retained=b.costs.retained+1))),
                     (a, replace(b, costs=replace(b.costs, cold_calls=4, cold_bytes=8194)))):
            with self.assertRaises(ValueError):
                self.compare(trials=(self.x, replace(self.y, measurements=rows)))

    def test_context_scope_and_bounds(self):
        a, b = self.contexts
        with patch.object(api, 'compare_batches', side_effect=AssertionError('unexpected traversal')):
            contexts = tuple(replace(a, cache=f'{i:064x}') for i in range(128))
            pins = a.pins + (replace(a.pins[0], resource='second'),)
            contexts = tuple(replace(c, pins=pins) for c in contexts)
            choices = (('stream', 'paged'), ('paged', 'stream'), ('paged', 'paged'), ('stream', 'stream'))
            result = self.compare(contexts=contexts, alternatives=choices, trials=())
            self.assertEqual(result.outcome, 'incomplete')  # 512 cells, no evidence
            with self.assertRaisesRegex(ValueError, 'invalid comparison size'):
                self.compare(contexts=contexts, alternatives=choices + (('grouped', 'paged'),), trials=())
            for change in (dict(package_id='other'), dict(head='b'*64), dict(capacity=4095), dict(trace='a'*64),
                           dict(permissions='a'*64), dict(protection='a'*64), dict(cache=a.cache),
                           dict(pins=(replace(b.pins[0], revision='a'*64),))):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    self.compare(contexts=(a, replace(b, **change)), trials=())
            for options in (dict(contexts=()), dict(trials=(self.x, self.x)), dict(ceilings={'peak':True}),
                            dict(ceilings={'other':1}), dict(alternatives=self.choices*2),
                            dict(contexts=(a,)*129), dict(alternatives=self.choices*65)):
                with self.assertRaises(ValueError):
                    self.compare(**options)
