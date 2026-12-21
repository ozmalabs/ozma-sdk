# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.record_batch import RecordBatch
from ozma_sdk.record_provider import RecordProvider, StaleVersion


class RecordBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.provider = RecordProvider(Path(self.temp.name) / 'records.sqlite')
        self.batch = RecordBatch(self.provider)
        self.provider.create('a', {'n': 0})
        self.provider.create('b', {'n': 0})

    def tearDown(self):
        self.temp.cleanup()

    def test_atomic_stale_and_callbacks(self):
        self.provider.update('b', 0, {'n': 4}, 'other')
        with self.assertRaises(StaleVersion):
            self.batch.apply(
                [
                    {'id': 'a', 'expected_version': 0, 'state': {'n': 1}},
                    {'id': 'b', 'expected_version': 0, 'state': {'n': 1}},
                ],
                'stale',
                authorize=lambda *_: True,
                admit=lambda *_: True,
            )
        self.assertEqual(self.provider.read('a')['version'], 0)
        with self.assertRaises(PermissionError):
            self.batch.apply(
                [{'id': 'a', 'expected_version': 0, 'state': {'n': 1}}],
                'denied',
                authorize=lambda *_: False,
                admit=lambda *_: True,
            )
        with self.assertRaises(ValueError):
            self.batch.apply(
                [{'id': 'a', 'expected_version': 0, 'state': {'n': 1}}],
                'declined',
                authorize=lambda *_: True,
                admit=lambda *_: False,
            )
        self.assertEqual(self.provider.read('a')['version'], 0)

    def test_replay_and_compensation(self):
        before = {key: self.provider.read(key) for key in ('a', 'b')}
        changes = [{'id': key, 'expected_version': 0, 'state': {'n': 1}} for key in ('a', 'b')]
        result = self.batch.apply(changes, 'batch-1', authorize=lambda *_: True, admit=lambda *_: True)
        self.assertEqual(
            self.batch.apply(changes, 'batch-1', authorize=lambda *_: True, admit=lambda *_: True), result
        )
        with self.assertRaises(PermissionError):
            self.batch.apply(changes, 'batch-1', authorize=lambda *_: False, admit=lambda *_: True)
        with self.assertRaises(ValueError):
            self.batch.apply(
                [{'id': 'a', 'expected_version': 0, 'state': {'n': 9}}],
                'batch-1',
                authorize=lambda *_: True,
                admit=lambda *_: True,
            )
        paired = {key: {'before': before[key], 'after': result[key]} for key in result}
        compensated = self.batch.compensate(
            paired, 'undo-1', authorize=lambda *_: True, admit=lambda *_: True
        )
        self.assertEqual(compensated['a']['state'], {'n': 0})
        self.assertEqual(compensated['b']['state'], {'n': 0})


if __name__ == '__main__':
    unittest.main()
