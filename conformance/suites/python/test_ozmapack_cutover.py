# SPDX-License-Identifier: MIT
import unittest
from dataclasses import FrozenInstanceError, replace
from itertools import product
from unittest.mock import patch

from ozma_sdk import ozmapack_cutover as api
from ozma_sdk.ozmapack_dependencies import Pin


class Cutover(unittest.TestCase):
    def setUp(self):
        self.trial = api.Trial('example', 'two-videos', 'run-1')
        bindings = tuple(api.Binding(Pin('a'*64, p, 'native', 'b'*64), 'old', 'new', (loss,))
                         for p, loss in [('A', 'feed'), ('B', 'dual')])
        self.scope = api.Scope(self.trial, 5, 7, bindings)
        self.limits = api.Limits(3, 12, 24, 42)
        self.rows = tuple(api.Sample(self.trial, t, b.pin, s, True,
                                    api.Confirmation(self.trial, b.pin, s, t, True),
                                    (('intact', True), (b.losses[0], True)))
                          for t in range(5, 8) for b in bindings for s in (b.old, b.new))

    def run_case(self, rows=None, scope=None, limits=None):
        return api.analyze_cutover(self.scope if scope is None else scope,
                                   self.rows if rows is None else rows,
                                   limits=self.limits if limits is None else limits)

    def test_frozen_and_exact(self):
        r = self.run_case()
        self.assertEqual(r.authority, 'none')
        self.assertEqual(r.synchronized.sustained.eligible, ((5, 7),))
        self.assertEqual(r.scope, self.scope)
        hash(r)
        with self.assertRaises(FrozenInstanceError):
            r.pins = ()
        with self.assertRaises(FrozenInstanceError):
            self.rows[0].grant = False

    def test_limits_before_analysis(self):
        with patch.object(api, '_state', side_effect=AssertionError):
            for key, cap in zip(vars(self.limits), (4096, 65536, 524288, 262144)):
                for value in (getattr(self.limits, key)-1, True, -1, cap+1, 2.0):
                    with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                        self.run_case(limits=replace(self.limits, **{key: value}))
            for start, end in ((True, 7), (-1, 7), (8, 7), (0, 2**63), (0, 2**63-1)):
                with self.assertRaises(ValueError):
                    self.run_case(scope=replace(self.scope, start=start, end=end))

    def test_grid_and_identity(self):
        a, b = self.scope.bindings
        for bindings in ((), [a,b], (a,a), (replace(a, new=a.old), b),
                         (replace(a, losses=('feed','feed')), b), (replace(a, losses=()), b)):
            with self.assertRaises(ValueError):
                self.run_case(scope=replace(self.scope, bindings=bindings))
        for rows in (self.rows[:-1], self.rows[::-1], list(self.rows), self.rows*2,
                     self.rows[:4]*3, self.rows[1:]+self.rows[:1]):
            with self.assertRaises(ValueError):
                self.run_case(rows)
        s = self.rows[-1]
        changes = [dict(boundary=True), dict(stage='old'), dict(pin=a.pin), dict(grant=1),
                   dict(tests=list(s.tests)), dict(tests=s.tests[::-1]), dict(tests=s.tests[:1]),
                   dict(tests=(('intact',True),('dual',1))), dict(tests=(s.tests[0],)*2)]
        for field in ('workload','trial_id','package_id'):
            changes.append(dict(trial=replace(self.trial, **{field:'other'})))
        for kw in (dict(pin=a.pin), dict(stage='old'), dict(boundary=8), dict(matched=1),
                   dict(trial=replace(self.trial, trial_id='other'))):
            changes.append(dict(confirmation=replace(s.confirmation, **kw)))
        for kw in changes:
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.run_case(self.rows[:-1]+(replace(s, **kw),))

    def test_gap_and_unknown(self):
        rows = list(self.rows)
        rows[5] = replace(rows[5], confirmation=replace(rows[5].confirmation, boundary=5))
        rows[3] = replace(rows[3], tests=(('intact', True), ('dual', False)), grant=None)
        r = self.run_case(tuple(rows))
        self.assertEqual(r.synchronized.new, api.Intervals(((7,7),), ((6,6),), ((5,5),)))
        rows[9] = replace(rows[9], confirmation=None)
        self.assertIsNone(self.run_case(tuple(rows)).synchronized_sustained)
        rows[9] = replace(rows[9], grant=False)
        self.assertIs(self.run_case(tuple(rows)).synchronized_sustained, False)

    def test_independent_disjoint(self):
        rows = tuple(replace(s, grant=(s.stage=='new') == (s.pin.resource=='A' or s.boundary==7))
                     for s in self.rows)
        r = self.run_case(rows)
        self.assertTrue(r.independent_sustained)
        self.assertFalse(r.synchronized_sustained)
        self.assertEqual(r.pins[0].sustained.eligible, ((5,5),))
        self.assertEqual(r.pins[1].sustained.eligible, ((7,7),))
        self.assertEqual(r.independent_coverage.eligible, ((5,7),))
        self.assertEqual(r.synchronized_coverage.eligible, ((7,7),))

    def test_maximum_sample_and_test_counts(self):
        names = tuple('loss-'+str(i) for i in range(7))
        bindings = tuple(api.Binding(replace(self.scope.bindings[0].pin, resource=str(i)),
                                     'old', 'new', names) for i in range(8))
        start = 2**63-4096
        scope = api.Scope(self.trial, start, 2**63-1, bindings)
        tests = tuple((k, True) for k in ('intact',)+names)
        rows = tuple(api.Sample(self.trial, t, b.pin, stage, True,
                                api.Confirmation(self.trial, b.pin, stage, t, True), tests)
                     for t in range(start, 2**63) for b in bindings for stage in ('old', 'new'))
        limits = api.Limits(4096, 65536, 524288, 38*4096)
        result = self.run_case(rows, scope, limits)
        self.assertEqual(result.synchronized.sustained.eligible, ((start, 2**63-1),))
        with self.assertRaisesRegex(ValueError, 'test limit'):
            self.run_case(rows, scope, replace(limits, tests=524287))

    def test_small_exhaustive_cuts(self):
        scope = replace(self.scope, end=6)
        for grants in product((True, False, None), repeat=8):
            rows = tuple(replace(s, grant=g) for s,g in zip(self.rows, grants))
            result = self.run_case(rows, scope)
            # Enumerate both pin cuts directly. Evaluate unknowns at both extremes.
            for joint in (False, True):
                outcomes = []
                for unknown in (False, True):
                    values = [unknown if g is None else g for g in grants]
                    outcomes.append(any(
                        all(values[4*t + 2*p + int(t >= cuts[p])]
                            for t in range(2) for p in range(2))
                        for cuts in product(range(2), repeat=2)
                        if not joint or cuts[0] == cuts[1]))
                expected = outcomes[0] if outcomes[0] == outcomes[1] else None
                observed = result.synchronized_sustained if joint else result.independent_sustained
                self.assertIs(observed, expected)
