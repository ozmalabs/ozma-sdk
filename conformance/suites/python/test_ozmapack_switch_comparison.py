# SPDX-License-Identifier: MIT
from dataclasses import fields, replace
import unittest

from ozma_sdk.ozmapack_schedule_comparison import Pass
from ozma_sdk.ozmapack_switch_comparison import Costs, Receipt, Request, Run, compare_switches


class SwitchTests(unittest.TestCase):
    def setUp(self):
        a, b = 'a'*64, 'b'*64
        self.q = Request('1'*64, '2'*64, '3'*64, ((3, 30),)*3, ((a, a, b),), 100,
                         Costs(4, 40, 6, 42, 400, 2))
        self.x = Run(0, 2, a, '4'*64, Pass(-1, 6, 60, 0, True, '5'*64, 0),
                     Pass(0, 3, 30, 0, True, '5'*64, 3), 4, 31, 100, 100)
        self.y = Run(2, 3, b, '6'*64, Pass(-1, 3, 30, 0, True, '7'*64, 0),
                     Pass(0, 1, 10, 0, True, '7'*64, 2), 2, 11, 100, 100)
        self.r = Receipt(self.q.demand, self.q.selection, self.q.epoch, (self.x, self.y))

    def compare(self, *rows, confirm=lambda *_: True, **kwargs):
        return compare_switches(replace(self.q, **kwargs), rows or (self.r,), confirm=confirm)

    def test_each_inclusive_ceiling(self):
        exact = self.compare()
        self.assertEqual((exact.outcome, exact.authority), ('complete', 'none'))
        self.assertEqual(exact.frontier[0].costs, self.q.ceilings)
        for field in fields(Costs):
            key = field.name
            limits = replace(self.q.ceilings, **{key: getattr(self.q.ceilings, key)-1})
            out = self.compare(ceilings=limits)
            self.assertEqual((out.outcome, out.frontier, out.ties), ('infeasible', (), ()))
            self.assertEqual(out.rows[0].excluded_by, (key,))
        self.assertEqual(len(self.compare(ceilings=Costs(0, 0, 0, 0, 0, 0)).rows[0].excluded_by), 6)

    def test_joint_frontier_and_ties(self):
        schedules = self.q.schedules + tuple((k*64,)*3 for k in 'cde')
        def fixed(key, n):
            trial = key*64
            run = Run(0, 3, trial, key + '9'*63, Pass(-1, 9, 90, 0, True, trial, 0),
                      Pass(0, n, n*10, 0, True, trial, 9-n), n, n*10, 100, 100)
            return replace(self.r, runs=(run,))
        out = self.compare(self.r, fixed('c', 5), fixed('d', 5), fixed('e', 6),
                           schedules=schedules, ceilings=Costs(6, 60, 6, 60, 400, 2))
        self.assertEqual(out.frontier, out.rows[:3])
        self.assertEqual(out.ties, (out.rows[1:3],))

    def test_grants_bound_twice(self):
        for denied in ('start', 'release'):
            seen = []
            def confirm(stage, q, rows):
                seen.append(stage)
                self.assertEqual((q, rows), (self.q, (self.r,)))
                return 1 if stage == denied else True
            with self.assertRaises(PermissionError):
                self.compare(confirm=confirm)
            self.assertEqual(seen[-1], denied)

    def test_archived_run_reuse(self):
        a, b = 'a'*64, 'b'*64
        def run(i, policy, handle, trial):
            return Run(i, i+1, policy, handle*64, Pass(-1, 3, 30, 0, True, trial*64, 0),
                       Pass(0, 1, 10, 0, True, trial*64, 2), 1, 10, 100, 100)
        x, y = run(0, a, '4', '5'), run(1, b, '6', '7')
        z = run(1, 'c'*64, '8', '9')

        def batch(first, last=z):
            return self.compare(replace(self.r, runs=(x, y)), replace(self.r, runs=(first, last)),
                                cold=self.q.cold[:2], schedules=((a, b), (first.policy, last.policy)))

        copy = replace(x, fill=replace(x.fill))
        result = batch(copy)
        self.assertEqual(result.ties, (result.rows,))
        self.assertEqual([r.costs for r in result.rows], [Costs(2, 20, 2, 20, 400, 2)]*2)
        self.assertEqual(batch(run(0, a, 'd', 'e')).outcome, 'complete')
        for label, first in (
            ('piece cost', replace(x, piece_bytes=11)),
            ('provider cost', replace(x, fill=replace(x.fill, bytes=9))),
            ('excluded cost', replace(x, piece_calls=5, piece_bytes=50)),
            ('policy', replace(x, policy='d'*64)),
            ('same trial, other handle', replace(x, handle='d'*64)),
            ('same handle, other trial', run(0, a, '4', 'd')),
            ('trial moved', run(0, b, 'd', '7')),
            ('handle moved', run(0, b, '6', 'd')),
            ('both moved', replace(y, start=0, stop=1)),
        ):
            with self.subTest(label=label), self.assertRaises(ValueError):
                batch(first)

    def test_trace_selection_epoch(self):
        for key in ('demand', 'selection', 'epoch'):
            with self.assertRaises(ValueError):
                self.compare(replace(self.r, **{key: 'f'*64}))
        for rows in ((), (None,), (self.r, self.r)):
            with self.assertRaises(ValueError):
                compare_switches(self.q, rows, confirm=lambda *_: True)
        with self.assertRaises(ValueError):
            self.compare(self.r, self.r, schedules=self.q.schedules*2)

    def test_contiguity_and_switches(self):
        x, y = self.x, self.y
        for runs in ((x,), (y, x), (x, None), (x, replace(y, start=1)), (x, replace(y, start=3)),
                     (x, replace(y, stop=4)), (x, replace(y, handle=x.handle)),
                     (x, replace(y, policy=x.policy)), (replace(x, stop=1), replace(x, start=1), y),
                     (x, replace(y, cold=replace(y.cold, trial=x.fill.trial), fill=replace(y.fill, trial=x.fill.trial)))):
            with self.assertRaises(ValueError):
                self.compare(replace(self.r, runs=runs))

    def test_incomplete_or_inconsistent_counters(self):
        x, y = self.x, self.y
        for bad in (dict(index=1), dict(index=False), dict(complete=False), dict(errors=1),
                    dict(calls=0, bytes=0, hits=3), dict(hits=0), dict(trial='e'*64), dict(bytes=31)):
            with self.assertRaises(ValueError):
                self.compare(replace(self.r, runs=(x, replace(y, fill=replace(y.fill, **bad)))))
        for bad in (dict(cold=replace(y.cold, calls=4)), dict(cold=replace(y.cold, hits=1)),
                    dict(piece_calls=False), dict(piece_bytes=9), dict(piece_calls=0),
                    dict(start_bytes=99), dict(release_bytes=0), dict(fill=None)):
            with self.assertRaises(ValueError):
                self.compare(replace(self.r, runs=(x, replace(y, **bad))))

    def test_bounds_and_overflow(self):
        for kwargs in (dict(cold=self.q.cold*43), dict(cold=((False, 1),)*3), dict(projection=0),
                       dict(schedules=list(self.q.schedules)), dict(ceilings=replace(self.q.ceilings, handles=True))):
            with self.assertRaises(ValueError):
                self.compare(**kwargs)
        n = 2**61
        with self.assertRaises(ValueError):
            self.compare(replace(self.r, runs=tuple(replace(r, start_bytes=n, release_bytes=n)
                                                    for r in self.r.runs)), projection=n)

    def test_late_bad_receipt_withholds_entire_comparison(self):
        schedule = ('c'*64,)*3
        with self.assertRaises(ValueError):
            self.compare(self.r, replace(self.r, runs=()), schedules=self.q.schedules + (schedule,))

    def test_revisited_policy_cannot_restore_old_handle(self):
        a, b = self.q.schedules[0][::2]
        def run(i, key, handle):
            trial = str(i)*64
            return Run(i, i+1, key, handle, Pass(-1, 3, 30, 0, True, trial, 0),
                       Pass(0, 1, 10, 0, True, trial, 2), 1, 10, 100, 100)
        runs = (run(0, a, '4'*64), run(1, b, '5'*64), run(2, a, '6'*64))
        result = self.compare(replace(self.r, runs=runs), schedules=((a, b, a),))
        self.assertEqual(result.rows[0].excluded_by, ('projection_bytes', 'handles'))
        with self.assertRaises(ValueError):
            self.compare(replace(self.r, runs=runs[:2] + (replace(runs[2], handle=runs[0].handle),)),
                         schedules=((a, b, a),))
