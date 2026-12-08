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
