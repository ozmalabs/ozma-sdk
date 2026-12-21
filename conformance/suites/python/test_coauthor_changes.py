# SPDX-License-Identifier: MIT
import importlib.util
import tempfile
import threading
import time
import unittest
from pathlib import Path

from ozma_sdk.coauthor import Document

_path = Path(__file__).resolve().parents[3] / 'examples' / 'coauthor' / 'changes.py'
_spec = importlib.util.spec_from_file_location('coauthor_changes', _path)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
Changes = _module.Changes


class ChangesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = Document(Path(self.tmp.name) / 'doc.db', 'hello', tracking=False)
        self.changes = Changes(self.doc, heartbeat=0.03)
        self.token = self.changes.call('/join', {'name': 'Ada'})['token']

    def tearDown(self):
        self.tmp.cleanup()

    def test_call_dispatch_is_explicit_and_returns_original_result(self):
        self.assertEqual(self.changes.call('/state', {'token': self.token}), self.doc.state(self.token))
        with self.assertRaises(ValueError):
            self.changes.call('/unknown', {})

    def test_poll_wakes_for_durable_change_and_returns_state(self):
        initial = self.changes.changes(self.token, 0)
        result = []
        waiter = threading.Thread(
            target=lambda: result.append(self.changes.changes(self.token, initial['cursor']))
        )
        waiter.start()
        time.sleep(0.005)
        self.changes.call('/edit', {'token': self.token, 'revision': 0, 'start': 0, 'end': 0, 'after': 'X'})
        waiter.join(1)
        self.assertFalse(waiter.is_alive())
        self.assertGreater(result[0]['cursor'], initial['cursor'])
        self.assertEqual(len(result[0]['state']['changes']), 1)

    def test_heartbeat_and_identical_presence(self):
        first = self.changes.changes(self.token, 0)
        self.changes.call('/presence', {'token': self.token, 'revision': 0, 'start': 0, 'end': 0})
        same = self.changes.changes(self.token, first['cursor'])
        self.assertEqual(same['cursor'], first['cursor'])
        before = time.monotonic()
        heartbeat = self.changes.changes(self.token, same['cursor'])
        self.assertGreaterEqual(time.monotonic() - before, 0.02)
        self.assertEqual(heartbeat['cursor'], same['cursor'])

    def test_unauthorized_token_does_not_block(self):
        before = time.monotonic()
        with self.assertRaises(PermissionError):
            self.changes.changes('invalid', self.changes.cursor)
        self.assertLess(time.monotonic() - before, 0.02)

    def test_restart_starts_cursor_independently_of_revision(self):
        self.changes.call('/edit', {'token': self.token, 'revision': 0, 'start': 0, 'end': 0, 'after': 'X'})
        restarted = Changes(self.doc, heartbeat=0.03)
        token = self.doc.join('Grace')
        self.assertEqual(restarted.changes(token, 0)['cursor'], 0)
        self.assertEqual(len(self.doc.state(token)['changes']), 1)


if __name__ == '__main__':
    unittest.main()
