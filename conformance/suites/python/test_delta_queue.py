# SPDX-License-Identifier: MIT
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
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

    def test_hold_checks_expiry_after_writer_contention(self):
        waiting = threading.Event()

        class ObservedQueue(WorkQueue):
            @contextmanager
            def _connect(self):
                with super()._connect() as db:
                    db.set_trace_callback(lambda sql: waiting.set() if sql.startswith(('BEGIN', 'UPDATE')) else None)
                    yield db

        self.queue.enqueue('a', 'w', 'c', {})
        first = self.queue.claim('w', 5)
        worker = ObservedQueue(self.queue.path, lambda: self.now)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with closing(sqlite3.connect(self.queue.path)) as writer:
                writer.execute('BEGIN IMMEDIATE')
                pending = pool.submit(worker.hold, 'a', first['token'])
                self.assertTrue(waiting.wait(5))
                self.now = 105
            pending.result(timeout=5)
        reopened = WorkQueue(self.queue.path, lambda: self.now)
        self.assertEqual(reopened.get('a')['status'], 'claimed')
        second = reopened.claim('w', 5)
        self.assertNotEqual(first['token'], second['token'])
        self.queue.hold('a', first['token'])
        reopened.start('a', second['token'])
        reopened.finish('a', second['token'], {'ok': True})
        self.assertIsNone(self.queue.claim('w', 5))

    def test_hold_release_invalidates_previous_claim(self):
        self.queue.enqueue('a', 'w', 'c', {})
        first = self.queue.claim('w', 5)
        self.queue.hold('a', first['token'])
        self.assertEqual(self.queue.get('a')['status'], 'held')
        self.assertIsNone(self.queue.claim('w', 5))
        self.queue.release('a')
        second = self.queue.claim('w', 5)
        with self.assertRaises(ValueError):
            self.queue.start('a', first['token'])
        self.queue.start('a', second['token'])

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
