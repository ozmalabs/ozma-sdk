# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from ozma_sdk.delta_delivery import Delivery


class DeliveryTest(unittest.TestCase):
    def test_backoff_is_durable_and_cleared_on_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'db'
            now = [10]
            replica = Mock(stream='events')
            delivery = Delivery(path, 'events', clock=lambda: now[0])
            fetch = Mock(side_effect=RuntimeError('offline'))
            with self.assertRaisesRegex(RuntimeError, 'offline'):
                delivery.tick(replica, fetch)
            self.assertEqual(delivery.status()['retry_at'], 1_000_000_010)
            restarted = Delivery(path, 'events', clock=lambda: now[0])
            self.assertEqual(restarted.tick(replica, fetch), 0)
            fetch.assert_called_once()
            now[0] = 1_000_000_010
            fetch.side_effect = None
            fetch.return_value = 3
            self.assertEqual(restarted.tick(replica, fetch), 3)
            self.assertEqual(
                restarted.status(), {'stream': 'events', 'failures': 0, 'retry_at': 0, 'error': None}
            )

    def test_stream_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            delivery = Delivery(Path(tmp) / 'db', 'events')
            with self.assertRaisesRegex(ValueError, 'stream mismatch'):
                delivery.tick(Mock(stream='other'), Mock())
