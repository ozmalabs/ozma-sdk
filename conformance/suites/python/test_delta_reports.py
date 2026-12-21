# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.delta_reports import report


class DeltaReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger = Ledger(Path(self.tmp.name) / 'ledger.sqlite')

    def test_historical_scoped_snapshot_pages_and_isolates(self):
        parent = self.ledger.append('code', 'change', {'status': 'applied', 'secret': 'hidden'})
        cursor = parent
        for i in range(1004):
            cursor = self.ledger.append('inventory', 'item', {'n': i}, parents=(cursor,))
        cutoff = self.ledger.append('workflow', 'transition', {'status': 'done'}, parents=(cursor,))
        later = self.ledger.append('infra', 'resource', {'body': 'hidden'}, parents=(cutoff,))

        result = report(self.ledger, cutoff, scopes={'code', 'inventory', 'workflow'})
        self.assertEqual(result['total'], 1006)
        self.assertEqual(result['impact']['code'], 1005)
        with self.assertRaises(ValueError):
            report(self.ledger, later, scopes={'code'})
        self.assertEqual(result['counts']['scope'], {'code': 1, 'inventory': 1004, 'workflow': 1})
        self.assertEqual(result['counts']['kind'], {'change': 1, 'item': 1004, 'transition': 1})
        self.assertEqual(result['counts']['status'], {'applied': 1, 'done': 1})
        self.assertNotIn(parent, repr(result))
        self.assertNotIn('hidden', repr(result))
        self.assertNotIn(later, repr(result))
        self.assertEqual(report(self.ledger, parent, scopes={'code'})['total'], 1)

    def test_rejects_unknown_cutoff_and_missing_scopes(self):
        self.ledger.append('code', 'change', {})
        with self.assertRaises(ValueError):
            report(self.ledger, 'missing', scopes={'code'})
        with self.assertRaises(ValueError):
            report(self.ledger, 'missing', scopes=None)


if __name__ == '__main__':
    unittest.main()
