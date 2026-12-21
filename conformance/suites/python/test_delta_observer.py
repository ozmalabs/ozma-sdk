# SPDX-License-Identifier: MIT
import tempfile
import threading
import unittest
from pathlib import Path

from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.delta_observer import Observer


class DeltaObserverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'observer.sqlite'
        self.observer = Observer(self.path, 'provider')

    def test_samples_append_only_on_change_and_unknown_hides_error(self):
        first = self.observer.sample(lambda: {'value': 1}, {'value': 1})
        same = self.observer.sample(lambda: {'value': 1}, {'value': 1})
        drift = self.observer.sample(lambda: {'value': 2}, {'value': 1})
        unknown = self.observer.sample(lambda: (_ for _ in ()).throw(RuntimeError('secret')), {'value': 1})
        self.assertEqual((first['sequence'], same['sequence']), (1, 1))
        self.assertEqual(drift['status'], 'drifted')
        self.assertEqual(unknown['status'], 'unknown')
        self.assertIsNone(unknown['actual'])
        self.assertNotIn('secret', repr(unknown))

    def test_serve_stops_and_project_is_idempotent_and_metadata_only(self):
        stop = threading.Event()
        self.observer.sample(lambda: {'token': 'private'}, {'token': 'different'})
        ledger = Ledger(Path(self.tmp.name) / 'ledger.sqlite')
        first = self.observer.project(ledger)
        second = self.observer.project(ledger)
        self.assertEqual(first, second)
        self.assertNotIn('private', repr(ledger.feed()))
        stop.set()
        self.observer.serve(dict, {}, stop, interval=1)
        with self.assertRaises(ValueError):
            self.observer.serve(dict, {}, stop, interval=0)


if __name__ == '__main__':
    unittest.main()
