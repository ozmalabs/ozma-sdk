from dataclasses import replace
import unittest

from ozma_sdk.ozmapack_schedule_comparison import (
    Request, Pass, Phase, Receipt, compare_schedule_prefixes)


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.q = Request('a'*64, 4096, ('b'*64, 'c'*64), ('d'*64, 'e'*64), 2, 900000, 23)
        def passes(key):
            return tuple(Pass(i, n, n*10, 0, True, key, 9-n) for i, n in enumerate((9, 4, 2, 1), -1))
        p = Phase(self.q.phases[0], passes('3'*64), 100, 4, 1, 15, 20, 500000, 'f'*64, '3'*64)
        last = Phase(self.q.phases[1], passes('4'*64), 0, 0, 8, 23, 31, 900000, '0'*64, '4'*64)
        self.a = Receipt(self.q.workload, 4096, self.q.schedules[0], 2, 10, (p, last))
        self.b = replace(self.a, schedule=self.q.schedules[1], phases=(p, replace(last, file_length=800000)))

    def run_case(self, *receipts, confirm=lambda *_: True, **kwargs):
        return compare_schedule_prefixes(replace(self.q, **kwargs), receipts or (self.a, self.b), confirm=confirm)

    def test_fill_once_variable_warm_ties(self):
        result = self.run_case()
        self.assertEqual((result.outcome, result.authority), ('complete', 'none'))
        self.assertEqual(result.rows, result.frontier)
        self.assertEqual(result.ties, (result.rows,))
        row = result.rows[0]
        self.assertEqual(row.axes, (14, 140, 100, 4, 9, 31, 23))
        self.assertEqual((row.cold_calls, row.cold_bytes, row.fill_calls, row.fill_bytes), (18, 180, 8, 80))
        self.assertEqual(self.run_case(max_file=899999).frontier, (result.rows[1],))
        short = self.run_case(max_retained=22, max_file=899999)
        self.assertEqual(short.outcome, 'infeasible')
        self.assertEqual([r.excluded_by for r in short.rows], [('retained', 'file_length'), ('retained',)])
        self.assertFalse(short.frontier or short.ties)

    def test_filter_before_dominance(self):
        x, y = self.a.phases
        fast = replace(self.a, phases=(replace(x, conversion_reads=0), y))
        self.assertEqual(self.run_case(fast, self.b).frontier[0].schedule, fast.schedule)
        self.assertEqual(self.run_case(fast, self.b, max_file=800000).frontier[0].schedule, self.b.schedule)

    def test_incomplete_even_when_excluded(self):
        x, y = self.a.phases
        obs = y.passes[-1]
        variants = [None, replace(y, checkpoint=None), replace(y, passes=y.passes[:-1])]
        variants += [replace(y, passes=y.passes[:-1]+(z,)) for z in
                     (None, replace(obs, errors=1), replace(obs, complete=False))]
        for a in [None, replace(self.a, phases=(x,))]+[replace(self.a, phases=(x, z)) for z in variants]:
            r = self.run_case(a, self.b, max_file=800000)
            self.assertEqual((r.outcome, r.rows, r.frontier, r.ties), ('incomplete', (), (), ()))
        self.assertEqual(self.run_case(self.a).outcome, 'incomplete')

    def test_identity_shape_and_bounds(self):
        for changes in (dict(warm=True), dict(warm=9), dict(max_file=-1), dict(max_retained=2**63),
                        dict(phases=self.q.phases[::-1]), dict(schedules=('a'*64,)*2), dict(workload='X'*64)):
            with self.assertRaises(ValueError):
                self.run_case(**changes)
        for changes in (dict(workload='1'*64), dict(alignment=65536), dict(warm=1), dict(schedule=self.b.schedule),
                        dict(base_retained=11), dict(phases=list(self.a.phases)), dict(phases=self.a.phases[::-1])):
            with self.assertRaises(ValueError):
                self.run_case(replace(self.a, **changes), self.b)
        x, y = self.a.phases
        for z in (replace(y, retained=22), replace(y, protection=1), replace(y, file_length=1),
                  replace(y, passes=y.passes[::-1]), replace(y, passes=y.passes+(y.passes[-1],)),
                  replace(y, passes=y.passes[:1]*4), replace(y, checkpoint='bad'), replace(y, conversion_reads=False)):
            with self.assertRaises(ValueError):
                self.run_case(replace(self.a, phases=(x, z)), self.b)
        for field in (dict(index=True), dict(calls=-1), dict(bytes=2**63), dict(bytes=0), dict(complete=1)):
            z = replace(y, passes=y.passes[:-1]+(replace(y.passes[-1], **field),))
            with self.assertRaises(ValueError):
                self.run_case(replace(self.a, phases=(x, z)), self.b)

    def test_cross_trial_and_missing_hits(self):
        x, y = self.a.phases
        for obs in (x.passes[-1], replace(y.passes[-1], hits=7), replace(y.passes[-1], bytes=91)):
            z = replace(y, passes=y.passes[:-1]+(obs,))
            with self.assertRaises(ValueError):
                self.run_case(replace(self.a, phases=(x, z)), self.b)

    def test_hit_count_bounds_saved_bytes(self):
        x, y = self.a.phases
        cold, fill, warm, last = y.passes
        for calls, hits, size in ((9, 0, 89), (8, 1, 90), (1, 8, 83)):
            obs = replace(last, calls=calls, hits=hits, bytes=size)
            z = replace(y, passes=(cold, fill, warm, obs))
            with self.assertRaises(ValueError):
                self.run_case(replace(self.a, phases=(x, z)), self.b)
        z = replace(y, passes=(replace(cold, bytes=65545), fill, warm,
                               replace(last, calls=8, hits=1, bytes=8)))
        with self.assertRaises(ValueError):
            self.run_case(replace(self.a, phases=(x, z)), self.b)

    def test_grants_and_substitution(self):
        for denied in range(4):
            calls = []

            def grant(q, r):
                self.assertEqual(q.max_file, 0)
                self.assertIs(r, (self.a, self.b)[len(calls) % 2])
                calls.append(r)
                return 1 if len(calls)-1 == denied else True

            with self.assertRaises(PermissionError):
                self.run_case(confirm=grant, max_file=0)
        x, y = self.a.phases
        swapped = replace(self.a, phases=(replace(x, checkpoint='2'*64), y))
        with self.assertRaises(PermissionError):
            self.run_case(swapped, self.b, confirm=lambda q, r: r in (self.a, self.b))
