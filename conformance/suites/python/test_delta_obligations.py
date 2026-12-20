# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_obligations import evaluate


class DeltaObligationsTests(unittest.TestCase):
    def test_deadline_is_inclusive(self):
        samples = [(10, False)]
        self.assertEqual(
            evaluate(samples, grace_ns=5, max_age_ns=20, now_ns=14),
            {'status': 'pending', 'since_ns': 10, 'deadline_ns': 15, 'overdue': False, 'last_known_ns': 10},
        )
        self.assertEqual(evaluate(samples, grace_ns=5, max_age_ns=20, now_ns=15)['status'], 'violated')
        self.assertTrue(evaluate(samples, grace_ns=5, max_age_ns=20, now_ns=15)['overdue'])

    def test_unknown_does_not_reset_failure_but_true_recovers(self):
        result = evaluate([(2, False), (4, None)], grace_ns=5, max_age_ns=20, now_ns=7)
        self.assertEqual((result['status'], result['since_ns'], result['deadline_ns']), ('unknown', 2, 7))
        self.assertTrue(result['overdue'])
        recovered = evaluate([(2, False), (4, None), (6, True)], grace_ns=5, max_age_ns=20, now_ns=6)
        self.assertEqual(
            recovered,
            {
                'status': 'healthy',
                'since_ns': None,
                'deadline_ns': None,
                'overdue': False,
                'last_known_ns': 6,
            },
        )

    def test_missing_and_stale_observations_are_unknown(self):
        self.assertEqual(
            evaluate([], grace_ns=3, max_age_ns=5, now_ns=10),
            {
                'status': 'unknown',
                'since_ns': None,
                'deadline_ns': None,
                'overdue': False,
                'last_known_ns': None,
            },
        )
        stale = evaluate([(2, True)], grace_ns=3, max_age_ns=5, now_ns=8)
        self.assertEqual(stale['status'], 'unknown')

    def test_timestamp_and_value_validation(self):
        for samples in ([(1, True), (1, False)], [(2, True), (1, False)], [(6, True)], [(1, 1)]):
            with self.subTest(samples=samples), self.assertRaises(ValueError):
                evaluate(samples, grace_ns=1, max_age_ns=2, now_ns=5)


if __name__ == '__main__':
    unittest.main()
