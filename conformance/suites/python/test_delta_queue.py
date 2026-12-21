# SPDX-License-Identifier: MIT
import tempfile
import threading
import unittest
from pathlib import Path

from ozma_sdk.delta_queue import WorkQueue


class DeltaQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.now = 100
        self.queue = WorkQueue(Path(self.temp.name) / 'queue.sqlite', lambda: self.now)

    def tearDown(self):
        self.temp.cleanup()

    def test_replay_and_strict_json(self):
        self.queue.enqueue('a', 'worker', 'cap', {'x': 1})
        self.queue.enqueue('a', 'worker', 'cap', {'x': 1})
        with self.assertRaises(ValueError):
            self.queue.enqueue('a', 'worker', 'cap', {'x': True})
        with self.assertRaises(ValueError):
            self.queue.enqueue('b', 'worker', 'cap', float('nan'))
        claim = self.queue.claim('worker', 10)
        self.assertEqual(claim['payload'], {'x': 1})
        self.assertEqual(set(self.queue.get('a')), {'attempt', 'status', 'result'})

    def test_expired_claim_reassigned_but_running_requires_reconcile(self):
        self.queue.enqueue('a', 'w', 'c', {})
        first = self.queue.claim('w', 5)
        self.now = 105
        second = self.queue.claim('w', 5)
        self.assertNotEqual(first['token'], second['token'])
        with self.assertRaises(ValueError):
            self.queue.start('a', first['token'])
        self.queue.start('a', second['token'])
        with self.assertRaises(ValueError):
            self.queue.reconcile('a', {'ok': True})
        self.now = 110
        with self.assertRaises(ValueError):
            self.queue.finish('a', second['token'], {})
        self.assertIsNone(self.queue.claim('w', 5))
        self.queue.reconcile('a', {'ok': True})
        self.assertEqual(self.queue.get('a'), {'attempt': 'a', 'status': 'finished', 'result': {'ok': True}})

    def test_concurrent_claims_are_unique(self):
        for i in range(8):
            self.queue.enqueue(str(i), 'w', 'c', i)
        claims = []
        lock = threading.Lock()

        def take():
            q = WorkQueue(self.queue.path, lambda: self.now)
            claim = q.claim('w', 100)
            with lock:
                claims.append(claim)

        threads = [threading.Thread(target=take) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len({c['attempt'] for c in claims}), 8)
        self.assertEqual(len({c['token'] for c in claims}), 8)


if __name__ == '__main__':
    unittest.main()
