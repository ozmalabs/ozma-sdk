# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.record_provider import RecordProvider, Rejected, StaleVersion


class RecordProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        path = Path(self.temp.name) / 'records.sqlite'
        self.provider = RecordProvider(path, Ledger(path))

    def tearDown(self):
        self.temp.cleanup()

    def test_named_record_history_replay_and_detached_observation(self):
        initial = self.provider.create('account/7', {'balance': 10})
        initial['state']['balance'] = 999
        self.assertEqual(self.provider.read('account/7')['state'], {'balance': 10})
        changed = self.provider.update('account/7', 0, {'balance': 8}, 'attempt-1')
        self.assertEqual(changed['version'], 1)
        self.assertEqual(self.provider.update('account/7', 0, {'balance': 8}, 'attempt-1'), changed)
        history = [
            entry for entry in self.provider.ledger.feed(limit=1000) if entry['scope'] == 'record/account/7'
        ]
        self.assertEqual([x['kind'] for x in history], ['proposal', 'observation', 'proposal', 'observation'])
        self.assertEqual(history[-1]['parents'], [history[-2]['point']])
        with self.assertRaises(ValueError):
            self.provider.update('account/7', 0, {'balance': 9}, 'attempt-1')

    def test_contention_conditional_write_and_callbacks(self):
        self.provider.create('r', {'n': 0})
        first = self.provider.update('r', 0, {'n': 1}, 'one')
        with self.assertRaises(StaleVersion):
            self.provider.update('r', 0, {'n': 2}, 'two')
        self.assertEqual(self.provider.read('r'), first)
        with self.assertRaises(PermissionError):
            self.provider.update('r', 1, {'n': 3}, 'denied', authorize=lambda *_: False)
        with self.assertRaises(Rejected):
            self.provider.update('r', 1, {'n': 4}, 'rejected', admit=lambda *_: False)
        self.assertEqual(self.provider.read('r')['state'], {'n': 1})
        with self.assertRaises(Rejected):
            self.provider.update('r', 1, {'n': 4}, 'rejected')
        self.assertEqual(sum(r['kind'] == 'rejection' for r in self.provider.ledger.feed()), 2)
        with self.assertRaises(PermissionError):
            self.provider.update('r', 0, {'n': 1}, 'one', authorize=lambda *_: False)

    def test_strict_json(self):
        self.provider.create('r', {})
        for value in (float('nan'), (1, 2)):
            with self.assertRaises(ValueError):
                self.provider.update('r', 0, value, 'bad')


if __name__ == '__main__':
    unittest.main()
