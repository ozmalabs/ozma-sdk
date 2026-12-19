# SPDX-License-Identifier: MIT
"""Controlled graph-visit measurement for one indexed admission policy."""
import unittest


import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
from profile_reference import IndexedFixture

class ApertureCost(unittest.TestCase):
    def test_fixed_workload_and_relevant_revocation(self):
        for unrelated in (1, 10_000):
            model = IndexedFixture(unrelated)
            model.establish('session', {'grant', 'link'})
            model.revoke('other:0')
            for _ in range(100):
                self.assertTrue(model.dispatch('session'))
            self.assertEqual(model.cost['invalidate'], 0)
            model.revoke('grant')
            self.assertFalse(model.dispatch('session'))
            self.assertEqual(dict(model.cost), dict(discovery=unrelated + 2, index=2,
                                                    dispatch=101, invalidate=1))

    def test_reestablish_replaces_reverse_edges_and_matches_fresh_rebuild(self):
        model = IndexedFixture(20)
        model.establish('target', {'grant', 'link'})
        model.establish('target', {'link'})
        model.establish('peer', {'grant'})

        fresh = IndexedFixture(20)
        fresh.establish('target', {'link'})
        fresh.establish('peer', {'grant'})

        self.assertEqual(model.dependencies['target'], {'link'})
        self.assertNotIn('target', model.users['grant'])
        self.assertIn('peer', model.users['grant'])
        self.assertEqual(model.cost['unlink'], 1)
        # Replacement scans/indexes the current fixture again; the extra work
        # is explicit rather than hidden in dispatch or revocation cost.
        self.assertEqual(model.cost['discovery'] - fresh.cost['discovery'], 22)
        self.assertEqual(model.cost['index'] - fresh.cost['index'], 2)

        for fixture in (model, fresh):
            fixture.revoke('other:0')
        self.assertTrue(model.dispatch('target'))
        self.assertTrue(fresh.dispatch('target'))
        self.assertEqual(model.active, fresh.active)
        self.assertEqual(model.cost['invalidate'], 0)

        for fixture in (model, fresh):
            fixture.revoke('grant')
        self.assertTrue(model.dispatch('target'))
        self.assertFalse(model.dispatch('peer'))
        self.assertEqual(model.active, fresh.active)
        self.assertEqual(model.cost['invalidate'], 1)

        for fixture in (model, fresh):
            fixture.revoke('link')
        self.assertFalse(model.dispatch('target'))
        self.assertEqual(model.active, fresh.active)
        self.assertEqual(model.cost['invalidate'], 2)
        self.assertEqual(
            {dep: set(users) for dep, users in model.users.items() if users},
            {dep: set(users) for dep, users in fresh.users.items() if users},
        )

    def test_required_iterable_is_snapshotted_and_missing_dependency_refuses(self):
        model = IndexedFixture(1)
        supplied = {'grant', 'link'}
        model.establish('target', iter(supplied))
        supplied.clear()
        self.assertEqual(model.dependencies['target'], {'grant', 'link'})
        self.assertTrue(model.dispatch('target'))

        model.establish('missing-target', (dep for dep in ['not-present']))
        self.assertEqual(model.dependencies['missing-target'], {'not-present'})
        self.assertFalse(model.dispatch('missing-target'))
