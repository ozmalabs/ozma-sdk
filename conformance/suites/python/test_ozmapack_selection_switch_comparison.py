# SPDX-License-Identifier: MIT
from dataclasses import fields, replace
import unittest

from ozma_sdk.ozmapack_switch_comparison import Costs, Pass, Receipt, Request, Run
from ozma_sdk.ozmapack_selection_switch_comparison import (
    Evidence, Inventory, Manifest, Scope, compare_selections)


def approve(*args):
    return True


class SelectionTests(unittest.TestCase):
    def setUp(self):
        scope = Scope(*(c*64 for c in '12345'))
        schedules = (('a'*64,), ('b'*64,))
        inventory = Inventory(100, 1, 10, 3, 30)
        costs = Costs(2, 20, 2, 20, 200, 1)
        self.q = Manifest(scope, ('c'*64, 'd'*64), schedules, inventory, costs, False)
        def batch(selection, keys):
            req = Request(scope.demand, selection, scope.epoch, ((2, 20),), schedules, 100, costs)
            receipts = []
            for i, key in enumerate(keys):
                trial = key*64
                run = Run(0, 1, schedules[i][0], 'f'+key*63, Pass(-1, 2, 20, 0, True, trial, 0),
                          Pass(0, 1+i, 10+10*i, 0, True, trial, 1-i), 1+i, 10+10*i, 100, 100)
                receipts.append(Receipt(scope.demand, selection, scope.epoch, (run,)))
            return Evidence(scope, inventory, req, tuple(receipts))
        self.x, self.y = (batch(k, ids) for k, ids in zip(self.q.selections, ('67', '89')))

    def compare(self, *batches, scope=approve, schedule=approve, **kwargs):
        return compare_selections(replace(self.q, **kwargs), batches or (self.x, self.y),
                                  confirm_scope=scope, confirm_schedule=schedule)

    def test_policy_specific_frontiers(self):
        result = self.compare()
        self.assertEqual(result.frontier, result.rows[::2])
        self.assertEqual(result.ties, (result.frontier,))
        same = self.compare(same_policy=True)
        self.assertEqual(same.frontier, same.rows)
        self.assertEqual(same.ties, (same.rows[::2], same.rows[1::2]))
        self.assertEqual(same.authority, 'none')

    def test_empty_replica_subsets(self):
        def one_byte(batch, inv):
            receipts = []
            for receipt in batch.receipts:
                run, = receipt.runs
                run = replace(run, cold=replace(run.cold, bytes=2), fill=replace(run.fill, bytes=run.fill.calls),
                              piece_bytes=run.piece_calls)
                receipts.append(replace(receipt, runs=(run,)))
            return replace(batch, inventory=inv, request=replace(batch.request, cold=((2, 2),)),
                           receipts=tuple(receipts))

        for slots, size in ((0, 0), (1, 0), (2, 0), (1, 1), (2, 1), (3, 1)):
            with self.subTest(slots=slots, size=size):
                inv = Inventory(100, slots, size, 3, 1)
                out = self.compare(one_byte(self.x, inv), one_byte(self.y, inv), inventory_limits=inv)
                self.assertEqual(out.outcome, 'complete')
                self.assertTrue(all(not row.excluded_by for row in out.rows))

    def test_impossible_subsets_and_empty_demand(self):
        for values in ((0, 1, 3, 30), (3, 29, 3, 30), (3, 0, 3, 1), (4, 0, 3, 1),
                       (1, 2, 3, 1), (0, 0, 0, 1), (0, 0, 3, 0), (0, 0, 0, 0)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.compare(self.x, replace(self.y, inventory=Inventory(100, *values)))
        with self.assertRaises(ValueError):
            self.compare(self.x, replace(self.y, request=replace(self.y.request, cold=((0, 0),))))

    def test_rotated_empty_replica_exclusions(self):
        inv = Inventory(100, 1, 0, 2, 30)
        batches = tuple(replace(b, inventory=inv) for b in (self.x, self.y))
        self.assertEqual(self.compare(*batches, inventory_limits=inv).outcome, 'complete')
        out = self.compare(*batches, inventory_limits=Inventory(99, 0, 0, 1, 29))
        self.assertEqual((out.outcome, len(out.rows), out.frontier, out.ties), ('infeasible', 4, (), ()))
        for row in out.rows:
            self.assertEqual(row.excluded_by, ('raw', 'staged_slots', 'union_slots', 'union_bytes'))

    def test_short_and_infeasible(self):
        for f in fields(Inventory):
            inv = self.q.inventory_limits
            out = self.compare(inventory_limits=replace(inv, **{f.name: getattr(inv, f.name)-1}))
            self.assertEqual((out.outcome, len(out.rows), out.frontier, out.ties), ('infeasible', 4, (), ()))
            self.assertTrue(all(r.excluded_by == (f.name,) for r in out.rows))
        traffic = replace(self.q.traffic_limits, handles=0)
        batches = [replace(b, request=replace(b.request, ceilings=traffic)) for b in (self.x, self.y)]
        out = self.compare(*batches, traffic_limits=traffic, inventory_limits=replace(self.x.inventory, raw=99))
        self.assertTrue(all(r.excluded_by == ('raw', 'handles') for r in out.rows))

    def test_missing_withholds_all(self):
        for batches in ((self.x,), (self.x, None), (self.x, replace(self.y, receipts=(None, None))),
                        (self.x, replace(self.y, receipts=self.y.receipts[:1]))):
            out = self.compare(*batches)
            self.assertEqual((out.outcome, out.rows, out.frontier, out.ties), ('incomplete', (), (), ()))

    def test_no_scope_or_identity_substitution(self):
        for f in fields(Scope):
            with self.assertRaises(ValueError):
                self.compare(self.x, replace(self.y, scope=replace(self.y.scope, **{f.name: '0'*64})))
        for b in (self.x, replace(self.y, receipts=self.y.receipts[::-1]),
                  replace(self.y, receipts=self.x.receipts), replace(self.y, inventory=replace(self.y.inventory, raw=99)),
                  replace(self.y, request=replace(self.y.request, schedules=self.q.schedules[::-1]))):
            with self.assertRaises(ValueError):
                self.compare(self.x, b)

    def test_no_cross_selection_relabelling(self):
        receipt = self.y.receipts[0]
        run = receipt.runs[0]
        for bad in (replace(run, handle=self.x.receipts[0].runs[0].handle),
                    replace(run, cold=replace(run.cold, trial='6'*64), fill=replace(run.fill, trial='6'*64))):
            with self.assertRaises(ValueError):
                self.compare(self.x, replace(self.y, receipts=(replace(receipt, runs=(bad,)), self.y.receipts[1])))

    def test_independent_confirmations(self):
        for check in ('scope', 'schedule'):
            for denied in ('start', 'release'):
                with self.assertRaises(PermissionError):
                    self.compare(**{check: lambda stage, *_: 1 if stage == denied else True})
        # Self-consistent truncation must still fail the independent manifest check.
        subset = self.q.schedules[:1]
        batches = [replace(b, request=replace(b.request, schedules=subset), receipts=b.receipts[:1])
                   for b in (self.x, self.y)]
        with self.assertRaises(PermissionError):
            self.compare(*batches, schedules=subset, scope=lambda stage, q, rows: q == self.q)

    def test_bounds(self):
        for changes in (dict(same_policy=1), dict(selections=self.q.selections*9),
                        dict(selections=self.q.selections[:1]*2), dict(schedules=self.q.schedules*65),
                        dict(schedules=self.q.schedules[:1]*2), dict(schedules=(('a'*64,)*129,)),
                        dict(inventory_limits=replace(self.q.inventory_limits, raw=False))):
            with self.assertRaises(ValueError):
                self.compare(**changes)

    def test_invalid_present_run_cannot_be_hidden_by_exclusion(self):
        r, other = self.y.receipts
        bad = replace(self.y, receipts=(replace(r, runs=()), other))
        with self.assertRaises(ValueError):
            self.compare(self.x, bad, inventory_limits=replace(self.q.inventory_limits, raw=0))

    def test_untrusted_selection_list(self):
        key = '0'*64
        fake = replace(self.y, request=replace(self.y.request, selection=key),
                       receipts=tuple(replace(r, selection=key) for r in self.y.receipts))
        with self.assertRaises(PermissionError):
            self.compare(self.x, fake, selections=(self.x.request.selection, key),
                         scope=lambda stage, q, rows: q.selections == self.q.selections)

    def test_complete_restricted_policy_matrix(self):
        permitted = self.q.schedules[1:]
        def restrict(b):
            return replace(b, request=replace(b.request, schedules=permitted), receipts=b.receipts[1:])
        result = self.compare(restrict(self.x), restrict(self.y), schedules=permitted,
                              scope=lambda stage, q, rows: q.schedules == permitted)
        self.assertEqual(len(result.rows), 2)
        self.assertTrue(all(r.schedule == permitted[0] for r in result.rows))
        with self.assertRaises(ValueError):
            self.compare(restrict(self.x), self.y, schedules=permitted)
