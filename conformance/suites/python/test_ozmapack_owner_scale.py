# SPDX-License-Identifier: MIT
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk import Package
from ozma_sdk.ozmapack_cache_history import (measure_budgeted_guarded_passes,
                                             measure_budgeted_guarded_passes_many)
from ozma_sdk.ozmapack_cache_projection import (Declaration, project_cache_claims_large,
                                                project_cache_claims_many)
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_plan_coverage import exact_plan_coverage_large, exact_plan_coverage_many
from ozma_sdk.ozmapack_reader import LeafPlan
from ozma_sdk.ozmapack_requirements import Request, Requirement
from ozma_sdk.ozmapack_schedule_live import RangeTrial


class OwnerScale(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        base = Path(tmp.name) / 'base'
        cls.thin = base.with_name('thin').resolve()
        cls.key = sha256(b'\0x').hexdigest()
        # Nine generations of 128 stable bindings. Only one revision changes per edit.
        revisions = {}
        pins = []
        with Package.create(base, package_id='owners') as p:
            for step in range(9):
                with p.workspace(expected=p.head) as w:
                    for i in (range(128) if not step else (0,)):
                        name = f'tile/{i}'
                        revisions[name] = w.put(name, b'x', metadata={'step': step})
                pins.extend(Pin(p.head, name, 'native', rev) for name, rev in revisions.items())
            p.verify(expected=p.head)
            p.thin(cls.thin, publish=lambda *_: None)
        cls.pack = Package.open(base)
        cls.addClassCleanup(cls.pack.close)
        cls.catalog = sha256(cls.thin.read_bytes()).hexdigest()
        cls.pins = tuple(pins)
        cls.decls = tuple(Declaration(Request(pin, Requirement(str(i), (), (('ram', 'allow'),))), 'p')
                          for i, pin in enumerate(pins))

    def setUp(self):
        self.fetches = []
        self.stages = []
        self.grants = []

    def project(self, declarations, fn=project_cache_claims_many, **limits):
        n = len(declarations)
        return fn(self.pack, self.pack.id, declarations, scopes=('ram',), scope='ram', partitions=('p',),
                  max_blocks=1, max_edges=0, max_memberships=n, max_claims=n, **limits)

    def coverage(self, pins, fn=exact_plan_coverage_many, *, length=1, **limits):
        return fn(self.pack, self.pack.id, pins, [(self.key, LeafPlan(length, ('copy',)))], scope='all',
                  max_blocks=1, max_edges=0, max_memberships=len(pins), max_entries=1,
                  max_locations=1, max_piece_bytes=length, **limits)

    def measure(self, owners, reads, fn=measure_budgeted_guarded_passes_many, *, approved=None,
                retain=True, refuse_stage=None, refuse_grant=None, **changes):
        # Build claims independently of the projection under test, including bypass references.
        expected = owners if approved is None else approved
        claims = ((self.key, 'p' if retain else None),) * len(owners)
        demands = tuple((pin, 0, 1) for pin in reads)
        trial = sha256(repr((owners, demands, claims)).encode()).hexdigest()
        plan = RangeTrial(self.pack.id, self.pack.head, self.catalog, trial, demands, 1, 1,
                          3 * len(reads), 3 * len(reads), (('p', 1),), claims)

        def confirm(pack, path, actual, declarations, scopes, scope):
            return (pack is self.pack and path == self.thin and actual == plan and declarations == expected
                    and scopes == ('ram',) and scope == 'ram')

        def epoch(stage, token, pack, path, actual, declarations, scopes, scope):
            self.stages.append(stage)
            return (stage != refuse_stage and token == 'v1' and pack is self.pack and path == self.thin
                    and actual == plan and declarations == owners and scopes == ('ram',) and scope == 'ram')

        allowed = set(reads)

        def authorize(pin, key):
            self.grants.append(pin)
            return pin in allowed and key == self.key and len(self.grants) != refuse_grant

        options = dict(scopes=('ram',), scope='ram', epoch='v1', confirm_epoch=epoch, confirm_owners=confirm,
                       authorize=authorize, admit=lambda *_: True, fetch=lambda k: self.fetches.append(k) or b'x',
                       max_blocks=1, max_edges=0, max_memberships=len(owners), max_claims=len(owners),
                       max_projection_bytes=2)
        return fn(self.pack, self.thin, plan, owners, **(options | changes))

    def test_existing_limits(self):
        ds, pins = self.decls[:128], self.pins[:128]
        self.assertEqual(self.project(ds, project_cache_claims_large), self.project(ds, max_owners=128))
        self.assertEqual(self.coverage(pins, exact_plan_coverage_large), self.coverage(pins, max_owners=128))
        self.assertEqual(self.measure(ds, pins, measure_budgeted_guarded_passes),
                         self.measure(ds, pins, max_owners=128, max_demands=128))
        with self.assertRaisesRegex(ValueError, 'invalid declarations'):
            self.project(self.decls[:129], project_cache_claims_large)
        with self.assertRaisesRegex(ValueError, 'invalid pin count'):
            self.coverage(self.pins[:129], exact_plan_coverage_large)
        with self.assertRaisesRegex(ValueError, 'partitioned selection'):
            self.measure(self.decls[:129], pins[:1], measure_budgeted_guarded_passes)
        with self.assertRaisesRegex(ValueError, 'invalid range trial'):
            self.measure(ds[:1], pins[:1] * 129, measure_budgeted_guarded_passes)

    def test_full_history(self):
        refs = tuple(range(1152))
        view = self.project(self.decls, max_owners=1152)
        self.assertEqual(view.claims, ((self.key, 'p'),) * 1152)
        self.assertEqual(view.leaves[self.key].references, refs)
        coverage = self.coverage(self.pins, max_owners=1152)
        self.assertTrue(coverage.exact)
        self.assertEqual(coverage.pins, self.pins)
        self.assertEqual(coverage.leaves[self.key].references, refs)
        result = self.measure(self.decls, self.pins, max_owners=1152, max_demands=1152)
        self.assertEqual([(p.calls, p.hits) for p in result.passes], [(1152, 0), (1, 1151), (0, 1152)])
        self.assertEqual(tuple(self.grants), self.pins * 4)  # Three passes plus final distinct pin checks.
        self.assertEqual(self.stages, ['start', 'release'])
        self.assertEqual((result.start.leaf_bytes, result.release.leaf_bytes, result.projection_bytes), (1, 1, 2))

    def test_independent_budgets(self):
        with self.assertRaisesRegex(ValueError, 'invalid declarations'):
            self.project(self.decls, max_owners=1151)
        with self.assertRaisesRegex(ValueError, 'invalid pin count'):
            self.coverage(self.pins, max_owners=1151)
        with self.assertRaisesRegex(ValueError, 'partitioned selection'):
            self.measure(self.decls, self.pins[:1], max_owners=1151, max_demands=1)
        with self.assertRaisesRegex(ValueError, 'invalid range trial'):
            self.measure(self.decls[:1], self.pins[:1] * 1152, max_owners=1, max_demands=1151)
        for bad in (True, 0, 1153, 1.0):
            with self.subTest(limit=bad), self.assertRaisesRegex(ValueError, 'owner limit'):
                self.measure(self.decls[:1], self.pins[:1], max_owners=bad, max_demands=1)
            with self.subTest(limit=bad), self.assertRaisesRegex(ValueError, 'demand limit'):
                self.measure(self.decls[:1], self.pins[:1], max_owners=1, max_demands=bad)
        self.assertEqual(self.fetches, [])
        result = self.measure(self.decls[:1], self.pins[:1] * 1152, max_owners=1, max_demands=1152)
        self.assertEqual([p.calls for p in result.passes], [1152, 1, 0])

    def test_exact_coverage_checks_last_binding_and_length(self):
        stale = replace(self.pins[-1], revision='0' * 64)
        with self.assertRaisesRegex(ValueError, 'revision mismatch'):
            self.coverage(self.pins[:-1] + (stale,), max_owners=1152)
        with self.assertRaisesRegex(ValueError, 'exact plan coverage required'):
            self.coverage(self.pins, max_owners=1152, length=2)

    def test_undemanded_final_owner(self):
        last = self.decls[-1].request
        rule = replace(last.requirement, cache=(('ram', 'deny'),))
        denied = self.decls[:-1] + (Declaration(replace(last, requirement=rule), 'p'),)
        view = self.project(denied, max_owners=1152)
        self.assertEqual(view.leaves[self.key].denied, (1151,))
        self.assertEqual(view.claims, ((self.key, None),) * 1152)
        # Remove both the conflicting owner and its claim. Only independent approval detects this.
        with self.assertRaisesRegex(PermissionError, 'selected owners'):
            self.measure(denied[:-1], self.pins[:1], approved=denied, max_owners=1152, max_demands=1)
        with self.assertRaisesRegex(ValueError, 'claims mismatch'):
            self.measure(denied, self.pins[:1], max_owners=1152, max_demands=1)
        self.assertEqual(self.fetches, [])
        result = self.measure(denied, self.pins[:1], retain=False, max_owners=1152, max_demands=1)
        self.assertEqual([p.calls for p in result.passes], [1, 1, 1])
        self.assertEqual(self.grants, [self.pins[0]] * 4)

    def test_projection_budget_shared_across_checks(self):
        for field, message in (('max_claims', 'cache claim limit'), ('max_memberships', 'membership limit')):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, message):
                self.measure(self.decls, self.pins[:1], max_owners=1152, max_demands=1, **{field: 1151})
        self.assertEqual(self.fetches, [])
        for cap, count in ((0, 0), (1, 2)):
            self.fetches.clear()
            self.stages.clear()
            with self.subTest(cap=cap), self.assertRaisesRegex(ValueError, 'projection byte limit'):
                self.measure(self.decls, self.pins[:1], max_owners=1152, max_demands=1, max_projection_bytes=cap)
            self.assertEqual(self.fetches, [self.key] * count)
            self.assertEqual(self.stages, ['start'])

    def test_epoch_and_live_grant_refusals(self):
        for stage, count in (('start', 0), ('release', 2)):
            self.fetches.clear()
            with self.subTest(stage=stage), self.assertRaisesRegex(PermissionError, 'grant epoch'):
                self.measure(self.decls[:129], self.pins[:1], max_owners=129, max_demands=1, refuse_stage=stage)
            self.assertEqual(self.fetches, [self.key] * count)
        for at in (3, 4):  # Warm hit, then final recheck.
            self.grants.clear()
            self.stages.clear()
            with self.subTest(at=at), self.assertRaisesRegex(PermissionError, 'range access denied'):
                self.measure(self.decls[:129], self.pins[:1], max_owners=129, max_demands=1, refuse_grant=at)
            self.assertEqual(len(self.grants), at)
            self.assertEqual(self.stages, ['start'])
