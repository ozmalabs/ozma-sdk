# SPDX-License-Identifier: MIT
import hashlib
import json
import unittest
from unittest.mock import Mock

from ozma_sdk.delta_archive import dump, load
from ozma_sdk.delta_recipe import validate


class DeltaArchiveTests(unittest.TestCase):
    def setUp(self):
        self.recipe = {
            'schema': 'org.ozma.delta-workflow/1',
            'run': 'offline-1',
            'nodes': {
                'a': {'scope': 'deployment', 'parents': [], 'forward': 'apply', 'compensate': 'undo'},
                'b': {
                    'scope': 'deployment',
                    'parents': ['a'],
                    'forward': 'publish',
                    'compensate': 'unpublish',
                },
            },
        }
        self.state = {
            'digest': validate(self.recipe),
            'undo': False,
            'nodes': {'a': 'succeeded', 'b': 'pending'},
            'audit': [
                {'node': 'a', 'status': 'running', 'owner': 'worker', 'fence': 1, 'leader': 1},
                {'node': 'a', 'owner': 'worker', 'evidence': 'verified', 'status': 'succeeded', 'fence': 1},
            ],
            'count': 2,
        }
        self.worker = Mock(recipe=self.recipe)
        self.worker.status.return_value = self.state

    def test_canonical_round_trip_keeps_full_audit(self):
        data = dump(self.worker)
        self.assertEqual(dump(self.worker), data)
        self.assertEqual(load(data, hashlib.sha256(data).hexdigest()), (self.recipe, self.state))

    def test_rejects_bad_digest_and_incoherent_archive(self):
        data = dump(self.worker)
        with self.assertRaises(ValueError):
            load(data, '0' * 64)
        for state in (
            {**self.state, 'digest': '0' * 64},
            {**self.state, 'nodes': {'a': 'failed'}},
            {**self.state, 'count': 3},
            {**self.state, 'audit': [{'node': 'b', 'status': 'succeeded'}]},
        ):
            bad = json.dumps(
                {'version': 1, 'recipe': self.recipe, 'state': state}, separators=(',', ':'), sort_keys=True
            ).encode()
            with self.assertRaises(ValueError):
                load(bad, hashlib.sha256(bad).hexdigest())

    def test_preserves_interrupted_running_state(self):
        self.state['nodes']['a'] = 'running'
        self.state['count'] = 1
        self.state['audit'] = [{'node': 'a', 'owner': 'worker', 'leader': 1, 'status': 'running', 'fence': 1}]
        self.worker.status.return_value = self.state
        data = dump(self.worker)
        self.assertEqual(load(data, hashlib.sha256(data).hexdigest())[1], self.state)


if __name__ == '__main__':
    unittest.main()
