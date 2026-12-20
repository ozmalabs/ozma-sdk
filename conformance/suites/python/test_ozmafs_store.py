# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.ozmafs_store import SnapshotStore


def valid(value):
    if not isinstance(value, dict) or set(value) != {'value'} or type(value['value']) is not int:
        raise ValueError('invalid state')
    return dict(value)


def project(state):
    return dict(state)


def propose(generation, base, edited, source):
    return {
        'generation': generation,
        'base': base,
        'changes': [] if base == edited else [{'value': edited['value']}],
        'source': source,
    }


def merge(state, proposals):
    result = dict(state)
    for proposal in proposals:
        for change in proposal['changes']:
            result['value'] = change['value']
    return result


class SnapshotStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'authority.db'
        self.store = SnapshotStore('toy/1', valid, project, propose, merge)
        self.store.init(self.path, {'value': 1})

    def tearDown(self):
        self.tmp.cleanup()

    def test_history_and_publish(self):
        proposal = propose(0, {'value': 1}, {'value': 2}, 'toy')
        self.assertEqual(self.store.publish(self.path, [proposal]), (1, {'value': 2}))
        self.assertEqual(self.store.history(self.path), [(0, {'value': 1}), (1, {'value': 2})])

    def test_wrong_recipe(self):
        other = SnapshotStore('other/1', valid, project, propose, merge)
        with self.assertRaises(ValueError):
            other.current(self.path)

    def test_stale_generation(self):
        proposal = propose(0, {'value': 1}, {'value': 2}, 'toy')
        self.store.publish(self.path, [proposal])
        with self.assertRaises(ValueError):
            self.store.publish(self.path, [], expected_generation=0)

    def test_base_must_be_retained_history(self):
        proposal = propose(0, {'value': 9}, {'value': 2}, 'toy')
        with self.assertRaises(ValueError):
            self.store.publish(self.path, [proposal])


if __name__ == '__main__':
    unittest.main()
