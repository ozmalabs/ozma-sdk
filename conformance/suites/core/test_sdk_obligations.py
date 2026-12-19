# SPDX-License-Identifier: MIT
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools'))
import sdk_obligations as laws
from profile_reference import IndexedFixture


class ObligationTests(unittest.TestCase):
    def test_catalog_and_observations(self):
        catalog = laws.load(laws.CATALOG)
        self.assertEqual(catalog['format'], 'org.ozma.obligations/1')
        self.assertTrue(catalog['assumptions'])
        self.assertEqual([row['id'] for row in catalog['laws']], list(laws.CHECKS))
        for row, count in zip(catalog['laws'], (147, 18, 16, 7, 12), strict=True):
            with self.subTest(law=row['id']):
                for field in ('requires', 'ensures', 'observable'):
                    self.assertTrue(row[field].strip())
                for field in ('source', 'contract'):
                    self.assertTrue((laws.ROOT / row[field]).is_file())
                self.assertEqual(row['cases'], count)
                result = laws.compare(laws.CHECKS[row['id']](), count)
                self.assertEqual(result['mismatches'], 0, result['first_mismatch'])

    def test_old_accumulating_index_is_detected(self):
        class Accumulating(IndexedFixture):
            def establish(self, target, required):
                self.dependencies.pop(target, None)
                super().establish(target, required)

        result = laws.compare(laws.aperture(Accumulating), 147)
        self.assertEqual(result['mismatches'], 36)
        self.assertEqual(result['first_mismatch']['inputs'], [('grant',), ('link',), 'grant'])

    def test_missing_repeated_and_typed_values(self):
        for cases in ([], [('a', True, True)] * 2):
            with self.assertRaises(ValueError):
                laws.compare(cases, 2)
        self.assertEqual(laws.compare([('a', True, 1)], 1)['mismatches'], 1)
