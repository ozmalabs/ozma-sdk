from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import sqlite3
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack_cache_history import (measure_budgeted_guarded_passes, measure_guarded_passes,
                                            validate_cache_history)
from ozma_sdk.ozmapack_cache_projection import Declaration
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_requirements import Request, Requirement
from ozma_sdk.ozmapack_schedule_live import RangeTrial


class SelectedHistory(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)/'base'
        self.path = base.with_name('thin')
        with Package.create(base, package_id='trial') as p:
            with p.workspace(expected=p.head) as w:
                w.put('a', b'x')
                w.put('b', b'y')
            self.earlier = Pin(p.head, 'a', 'native', p.resolve('a').revision)
            self.old_b = p.resolve('b').revision
            with p.workspace(expected=p.head) as w:
                w.put('b', b'x')
            self.a, self.b = (Pin(p.head, k, 'native', p.resolve(k).revision) for k in ('a', 'b'))
            p.verify(expected=p.head)
            p.thin(self.path, publish=lambda *_: None)
        self.source = Package.open(base)
        self.addCleanup(self.source.close)
        self.decls = tuple(Declaration(Request(point, Requirement(str(i), (), (('ram', 'allow'),))), point.resource)
                           for i, point in enumerate((self.a, self.a, self.b)))
        self.key = sha256(b'\0x').hexdigest()
        self.plan = RangeTrial('trial', self.a.generation, self.digest(), 'a'*64, ((self.a, 0, 1),),
                               1, 2, 3, 3, (('a', 1), ('b', 1)), ((self.key, None),)*3)
        self.calls = []

    def digest(self):
        return sha256(self.path.read_bytes()).hexdigest()

    def owners(self, pack, path, plan, declarations, scopes, scope):
        self.calls.append(plan)
        return (pack is self.source and path == self.path.resolve() and declarations == self.decls
                and (scopes, scope) == (('ram',), 'ram') and plan.partitions == self.plan.partitions)

    def check(self, plan=None, declarations=None, **changes):
        options = dict(scopes=('ram',), scope='ram', confirm_owners=self.owners,
                       max_blocks=1, max_edges=0, max_memberships=3, max_claims=3)
        return validate_cache_history(self.source, self.path, plan or self.plan,
                                      declarations or self.decls, **(options | changes))

    def test_duplicate_and_unqueried_owner(self):
        result = self.check()
        self.assertEqual(result.authority, 'none')
        self.assertEqual(result.leaves[self.key].references, (0, 1, 2))
        self.assertTrue(result.leaves[self.key].partition_conflict)
        self.assertEqual(self.calls, [self.plan]*2)
        for claims in (self.plan.claims[:-1], ((self.key, 'a'),)*2, self.plan.claims*2, ()):
            with self.assertRaisesRegex(ValueError, 'claims mismatch'):
                self.check(replace(self.plan, claims=claims))
        # Dropping both the owner and its claims requires independent confirmation.
        with self.assertRaises(PermissionError):
            self.check(replace(self.plan, claims=((self.key, 'a'),)*2), self.decls[:-1])

    def guarded(self, **changes):
        def approve(stage, epoch, pack, path, plan, declarations, scopes, scope):
            return (epoch == 'v1' and pack is self.source and path == self.path.resolve()
                    and plan == self.plan and declarations == self.decls and (scopes, scope) == (('ram',), 'ram'))

        options = dict(pack=self.source, path=self.path, plan=self.plan, declarations=self.decls,
                       scopes=('ram',), scope='ram', epoch='v1', confirm_epoch=approve, confirm_owners=self.owners,
                       authorize=lambda p, k: p == self.a and k == self.key, fetch=lambda k: b'x', admit=lambda *_: True,
                       max_blocks=1, max_edges=0, max_memberships=3, max_claims=3)
        measure = measure_budgeted_guarded_passes if 'max_projection_bytes' in changes else measure_guarded_passes
        return measure(**(options | changes))

    def test_projection_budget_counts_both_validations(self):
        expected = self.guarded()
        self.calls.clear()
        result = self.guarded(max_projection_bytes=2)
        self.assertEqual(result.passes, expected)
        self.assertEqual(result.authority, 'none')
        self.assertEqual(self.calls, [self.plan]*4)
        self.assertEqual(result.projection_bytes, 2)
        for cost in (result.start, result.release):
            self.assertEqual((cost.leaf_blocks, cost.leaf_bytes, cost.branch_blocks, cost.branch_bytes),
                             (1, 1, 0, 0))  # Three references to the same one-byte leaf.
        for cap in (-1, True, 1.0, None, (4 << 30)+1):
            with self.assertRaisesRegex(ValueError, 'projection byte limit'):
                self.guarded(max_projection_bytes=cap)

    def test_projection_stop_before_select(self):
        for cap in (0, 1):
            statements, fetches, stages = [], [], []
            self.source.db.set_trace_callback(statements.append)
            try:
                with self.assertRaisesRegex(ValueError, 'projection byte limit'):
                    self.guarded(max_projection_bytes=cap, fetch=lambda k: fetches.append(k) or b'x',
                                 confirm_epoch=lambda stage, *_: stages.append(stage) or True)
            finally:
                self.source.db.set_trace_callback(None)
            self.assertEqual(sum(q.startswith('SELECT data FROM blocks') for q in statements), cap)
            self.assertEqual(len(fetches), 3*cap)
            self.assertEqual(stages, ['start'])
            self.assertFalse(self.source.db.in_transaction)

    def test_projection_budget_preserves_refusals(self):
        for change in (dict(confirm_epoch=lambda stage, *_: stage == 'start'),
                       dict(confirm_owners=lambda *_: False), dict(authorize=lambda *_: False)):
            with self.assertRaises(PermissionError):
                self.guarded(max_projection_bytes=2, **change)
        with self.assertRaisesRegex(ValueError, 'cache claim limit'):
            self.guarded(max_projection_bytes=2, max_claims=2)
        db = sqlite3.connect(self.source.path, isolation_level=None)
        self.addCleanup(db.close)
        with db:
            db.execute('UPDATE blocks SET data=? WHERE hash=?', (b'z', self.key))
        with self.assertRaisesRegex(ValueError, 'corrupt block'):
            self.guarded(max_projection_bytes=2)
        self.assertFalse(self.source.db.in_transaction)

    def test_stored_length_before_corrupt_payload(self):
        db = sqlite3.connect(self.source.path, isolation_level=None)
        self.addCleanup(db.close)
        db.execute('UPDATE blocks SET data=? WHERE hash=?', (b'longer', self.key))
        statements = []
        self.source.db.set_trace_callback(statements.append)
        try:
            with self.assertRaisesRegex(ValueError, 'projection byte limit'):
                self.guarded(max_projection_bytes=2)
            self.assertFalse(any(q.startswith('SELECT data FROM blocks') for q in statements))
            with self.assertRaisesRegex(ValueError, 'corrupt block'):
                self.guarded(max_projection_bytes=6)
        finally:
            self.source.db.set_trace_callback(None)
        self.assertFalse(self.source.db.in_transaction)

    def test_projection_budget_branch_and_empty_leaf(self):
        base = self.path.with_name('branch')
        self.path = self.path.with_name('branch-thin')
        payload = {}
        with Package.create(base, package_id='trial') as p:
            with p.workspace(expected=p.head) as w:
                w.put('a', b'x'*8192, layout='paged')
                w.put('empty', b'')
            pins = tuple(Pin(p.head, k, 'native', p.resolve(k).revision) for k in ('a', 'empty'))
            branch = len(p.block(p.resolve('a').root))
            p.verify(expected=p.head)
            p.thin(self.path, publish=payload.__setitem__)
        self.source = Package.open(base)
        self.addCleanup(self.source.close)
        self.decls = tuple(Declaration(Request(pin, Requirement(pin.resource, (), (('ram', 'allow'),))), 'a')
                           for pin in pins)
        self.plan = replace(self.plan, head=pins[0].generation, catalog=self.digest(), demands=((pins[0], 0, 1),),
                            claims=tuple((sha256(b'\0'+v).hexdigest(), 'a') for v in (b'x'*4096, b'')),
                            max_leaf_bytes=3*4096)
        options = dict(max_blocks=3, max_edges=2, authorize=lambda p, k: p == pins[0] and k in payload,
                       fetch=payload.__getitem__)
        limit = 2*(branch+4096)
        result = self.guarded(max_projection_bytes=limit, **options)
        self.assertEqual(result.projection_bytes, limit)
        for cost in (result.start, result.release):
            self.assertEqual((cost.leaf_blocks, cost.leaf_bytes, cost.branch_blocks, cost.branch_bytes),
                             (2, 4096, 1, branch))
        for cap in (branch-1, branch+4095, 2*branch+4095, limit-1):
            with self.assertRaisesRegex(ValueError, 'projection byte limit'):
                self.guarded(max_projection_bytes=cap, **options)

    def test_guarded_passes_and_explicit_freshness(self):
        result = self.guarded()
        self.assertEqual([(p.index, p.calls, p.bytes, p.hits) for p in result],
                         [(-1, 1, 1, 0), (0, 1, 1, 0), (1, 1, 1, 0)])
        self.assertEqual(self.calls, [self.plan]*4)
        self.assertEqual(self.guarded(), result)  # Reuse depends on caller approval.
        with self.assertRaises(PermissionError):
            self.guarded(plan=replace(self.plan, trial='b'*64))
        with self.assertRaises(PermissionError):
            self.guarded(epoch='obsolete')
        with self.assertRaises(ValueError):
            self.guarded(max_claims=2)

    def test_guarded_late_grant_change(self):
        # The final owner check runs after all distinct leaf rechecks.
        events = []
        current = 'v1'

        def owner(*args):
            nonlocal current
            events.append('owner')
            if events.count('owner') == 4:
                current = 'v2'
            return self.owners(*args)

        def grant(pin, key):
            events.append('leaf')
            return current == 'v1' and pin == self.a and key == self.key

        def approve(stage, epoch, pack, path, plan, declarations, scopes, scope):
            events.append(stage)
            return epoch == current and plan is self.plan and declarations is self.decls

        with self.assertRaisesRegex(PermissionError, 'grant epoch'):
            self.guarded(confirm_owners=owner, confirm_epoch=approve, authorize=grant)
        self.assertEqual(events, ['start'] + ['owner']*2 + ['leaf']*4 + ['owner']*2 + ['release'])

    def test_guarded_identical_source_replacement(self):
        def swap():
            path = self.source.path
            tmp = path.with_name('replacement')
            shutil.copyfile(path, tmp)
            tmp.replace(path)

        def fetch(key):
            if not moved:
                swap()
                moved.append(True)
            return b'x'

        moved = []
        with self.assertRaisesRegex(ValueError, 'source changed across trial'):
            self.guarded(fetch=fetch)

        def approve(stage, *args):
            if stage == 'release':
                swap()
            return True

        with self.assertRaisesRegex(ValueError, 'source changed across trial'):
            self.guarded(confirm_epoch=approve)

    def test_guarded_refusals(self):
        for denied in ('start', 'release'):
            with self.assertRaisesRegex(PermissionError, 'grant epoch'):
                self.guarded(confirm_epoch=lambda stage, *_: 1 if stage == denied else True)
        with self.assertRaisesRegex(PermissionError, 'selected owners'):
            self.guarded(confirm_owners=lambda *_: False)
        with self.assertRaisesRegex(PermissionError, 'range access denied'):
            self.guarded(authorize=lambda *_: False)
        omitted = replace(self.plan, claims=((self.key, 'a'),)*2)
        with self.assertRaisesRegex(ValueError, 'claims mismatch'):
            self.guarded(plan=omitted, confirm_epoch=lambda *_: True)
        with self.assertRaisesRegex(PermissionError, 'selected owners'):
            self.guarded(plan=omitted, declarations=self.decls[:-1], confirm_epoch=lambda *_: True)

    def test_exact_selection_and_range_limits(self):
        for change in (dict(max_blocks=0), dict(max_claims=2), dict(max_memberships=2), dict(max_edges=False)):
            with self.assertRaises(ValueError):
                self.check(**change)
        for change in (dict(max_accesses=2), dict(max_leaf_bytes=2), dict(partitions=None, claims=None),
                       dict(head='f'*64), dict(catalog='1'*64), dict(demands=((self.a, 0, 2),))):
            with self.assertRaises(ValueError):
                self.check(replace(self.plan, **change))

    def test_unselected_pin_same_revision(self):
        self.assertEqual(self.earlier.revision, self.a.revision)
        for length in (0, 1):
            with self.assertRaisesRegex(ValueError, 'unselected demand'):
                self.check(replace(self.plan, demands=((self.earlier, 0, length),)))

    def test_identical_claims_do_not_confirm_owners(self):
        first = self.decls[0]
        changed = (replace(first, request=replace(first.request, pin=self.earlier)), *self.decls[1:])
        # Both selections project to the same three bypasses; only one was approved.
        with self.assertRaises(PermissionError):
            self.check(declarations=changed)
        alternate = self.check(declarations=changed, confirm_owners=lambda *args: args[3] == changed)
        self.assertEqual(alternate.claims, self.plan.claims)
        self.assertNotEqual(alternate.declarations, self.decls)

    def test_local_source_required(self):
        original = self.source
        for kwargs in (dict(writable=True), dict(blocks=lambda key: self.fail('unexpected fetch'))):
            with Package.open(original.path, **kwargs) as source:
                with patch.object(self, 'source', source), self.assertRaisesRegex(ValueError, 'local history'):
                    self.check()

    def test_same_head_drift_outside_demand(self):
        db = sqlite3.connect(self.path)
        try:
            db.execute('UPDATE changes SET revision=? WHERE resource=? AND seq=2', (self.old_b, 'b'))
            db.commit()
        finally:
            db.close()
        with self.assertRaisesRegex(ValueError, 'selected binding mismatch'):
            self.check(replace(self.plan, catalog=self.digest()))

    def test_refusal_and_late_replacement(self):
        for flags in ((1,), (True, False)):
            values = iter(flags)
            with self.assertRaises(PermissionError):
                self.check(confirm_owners=lambda *_: next(values))

        def swap(*args):
            if self.calls:
                other = self.path.with_name('other')
                shutil.copyfile(self.path, other)
                other.replace(self.path)
            return self.owners(*args)

        with self.assertRaisesRegex(ValueError, 'history changed'):
            self.check(confirm_owners=swap)
