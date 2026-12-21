# SPDX-License-Identifier: MIT
import threading
import time
import unittest
from unittest.mock import Mock

from ozma_sdk.delta_lease import Lease
from ozma_sdk.delta_renew import Renewing


class RenewingTests(unittest.TestCase):
    def setUp(self):
        self.lease = Lease('scope', 'owner', 4, time.time_ns() + 5_000_000_000, '12:token')

    def test_renews_and_exposes_latest_without_releasing(self):
        renewed = Lease('scope', 'owner', 4, self.lease.expires_ns + 1_000_000_000, '12:token')
        called = threading.Event()
        leases = Mock()

        def renew(lease, ttl):
            called.set()
            return renewed

        leases.renew.side_effect = renew
        with Renewing(leases, self.lease, 60_000_000) as keeper:
            self.assertTrue(called.wait(1))
            deadline = time.monotonic() + 1
            while keeper.current() == self.lease and time.monotonic() < deadline:
                time.sleep(0.001)
            self.assertEqual(keeper.current(), renewed)
        leases.release.assert_not_called()
        leases.renew.assert_called_once_with(self.lease, 20_000_000)

    def test_renewal_failure_is_reported_and_thread_stops(self):
        failure = ValueError('lost')
        called = threading.Event()
        leases = Mock()

        def renew(*args):
            called.set()
            raise failure

        leases.renew.side_effect = renew
        keeper = Renewing(leases, self.lease, 30_000_000)
        with keeper:
            self.assertTrue(called.wait(1))
            with self.assertRaisesRegex(ValueError, 'lost'):
                keeper.current()
        self.assertFalse(keeper._thread.is_alive())
        leases.release.assert_not_called()

    def test_identity_change_is_reported(self):
        leases = Mock()
        leases.renew.return_value = Lease('scope', 'owner', 5, self.lease.expires_ns, '12:token')
        keeper = Renewing(leases, self.lease, 30_000_000)
        with keeper:
            deadline = time.monotonic() + 1
            while keeper._error is None and time.monotonic() < deadline:
                time.sleep(0.001)
            with self.assertRaisesRegex(ValueError, 'identity changed'):
                keeper.current()


if __name__ == '__main__':
    unittest.main()
