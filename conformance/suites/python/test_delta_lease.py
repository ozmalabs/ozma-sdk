# SPDX-License-Identifier: MIT
import tempfile
import threading
import unittest
from pathlib import Path

from ozma_sdk.delta_lease import Leases


class DeltaLeaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = [100]
        self.leases = Leases(Path(self.tmp.name) / 'leases.sqlite', clock=lambda: self.now[0])

    def test_expiry_takeover_fences_and_stales_old_lease(self):
        old = self.leases.acquire('scope', 'one', 10)
        self.assertTrue(self.leases.check(old))
        with self.assertRaises(ValueError):
            self.leases.acquire('scope', 'two', 10)
        self.now[0] = 110
        new = self.leases.acquire('scope', 'two', 10)
        self.assertGreater(new.fence, old.fence)
        with self.assertRaises(ValueError):
            self.leases.check(old)
        with self.assertRaises(ValueError):
            self.leases.renew(old, 10)

    def test_release_does_not_reset_fence_and_token_is_opaque(self):
        lease = self.leases.acquire('scope', 'one', 20)
        renewed = self.leases.renew(lease, 30)
        self.assertEqual(renewed.fence, lease.fence)
        self.leases.release(renewed)
        next_lease = self.leases.acquire('scope', 'two', 20)
        self.assertGreater(next_lease.fence, lease.fence)
        self.assertNotEqual(next_lease.token, lease.token)

    def test_concurrent_acquire_has_one_winner(self):
        barrier = threading.Barrier(8)
        results = []
        lock = threading.Lock()

        def acquire(i):
            barrier.wait()
            try:
                value = self.leases.acquire('contended', str(i), 100)
            except ValueError:
                value = None
            with lock:
                results.append(value)

        threads = [threading.Thread(target=acquire, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sum(value is not None for value in results), 1)

    def test_fenced_callback_receives_fence_and_rejects_stale(self):
        lease = self.leases.acquire('scope', 'one', 10)
        self.assertEqual(self.leases.fenced(lease, lambda fence: fence), lease.fence)
        self.now[0] = 110
        with self.assertRaises(ValueError):
            self.leases.fenced(lease, lambda _: self.fail('stale callback invoked'))
