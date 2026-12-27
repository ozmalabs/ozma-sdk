from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import sqlite3
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack_cache_history import validate_cache_history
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
