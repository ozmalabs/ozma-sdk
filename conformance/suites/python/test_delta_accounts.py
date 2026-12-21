# SPDX-License-Identifier: MIT
import tempfile
import threading
import unittest
from pathlib import Path

from ozma_sdk.delta_accounts import Accounts


class AccountsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'accounts.sqlite'
        self.accounts = Accounts(self.path, {'cpu': 5, 'disk': 2})

    def test_reservation_intervals_replay_and_atomic_capacity(self):
        a = self.accounts
        a.reserve('a', 'cpu', 3, 0, 10)
        a.reserve('a', 'cpu', 3, 0, 10)
        a.reserve('b', 'cpu', 2, 5, 15)
        a.reserve('c', 'cpu', 3, 10, 12)
        with self.assertRaises(ValueError):
            a.reserve('d', 'cpu', 1, 6, 7)
        with self.assertRaises(ValueError):
            a.reserve('a', 'cpu', 2, 0, 10)
        Accounts(self.path, {'cpu': 5, 'disk': 2})
        with self.assertRaises(ValueError):
            Accounts(self.path, {'cpu': 4, 'disk': 2})

    def test_settlement_report_and_validation(self):
        a = self.accounts
        a.reserve('one', 'cpu', 4, 3, 9)
        a.settle('one', 3, 7)
        a.settle('one', 3, 7)
        self.assertEqual(
            a.report(),
            {
                'planned_cost': 28,
                'actual_cost': 21,
                'orders': [
                    {
                        'order': 'one',
                        'resource': 'cpu',
                        'units': 4,
                        'start': 3,
                        'end': 9,
                        'actual': 3,
                        'rate': 7,
                        'planned_cost': 28,
                        'actual_cost': 21,
                    }
                ],
            },
        )
        for args in [('x', 'nope', 1, 0, 1), ('x', 'cpu', 1, 2, 2), ('x', 'cpu', True, 0, 1)]:
            with self.assertRaises(ValueError):
                a.reserve(*args)
        with self.assertRaises(ValueError):
            a.settle('one', 5, 7)
        with self.assertRaises(ValueError):
            a.settle('one', 3, 8)

    def test_concurrent_capacity_check(self):
        barrier = threading.Barrier(2)
        outcomes = []

        def reserve(order):
            barrier.wait()
            try:
                self.accounts.reserve(order, 'disk', 2, 0, 10)
                outcomes.append(True)
            except ValueError:
                outcomes.append(False)

        threads = [threading.Thread(target=reserve, args=(str(i),)) for i in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(outcomes), [False, True])
        self.assertEqual(len(self.accounts.report()['orders']), 1)


if __name__ == '__main__':
    unittest.main()
