# SPDX-License-Identifier: MIT
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ozma_sdk.inventory_store import current, history, init, propose, publish


class InventoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'inventory.sqlite'
        init(
            self.path,
            {
                'devices': [{'id': 1, 'name': 'Fan', 'location_id': 1, 'limit': 60, 'calibration': 'secret'}],
                'locations': [{'id': 1, 'name': 'Room'}],
            },
        )

    def tearDown(self):
        self.tmp.cleanup()

    def proposal(self, **edits):
        g, base = current(self.path)
        edited = {'devices': [dict(base['devices'][0], **edits)], 'locations': base['locations']}
        return propose(g, base, edited, 'files')

    def test_private_history_and_noop(self):
        g, state = current(self.path)
        self.assertEqual(g, 0)
        self.assertNotIn('calibration', state['devices'][0])
        self.assertEqual(publish(self.path, [self.proposal(limit=60)])[0], 0)
        self.assertEqual(publish(self.path, [self.proposal(limit=70)])[1]['devices'][0]['limit'], 70)
        self.assertEqual(history(self.path)[-1][1]['devices'][0]['limit'], 70)

    def test_independent_replay_and_conflict(self):
        g, base = current(self.path)
        a = propose(
            g,
            base,
            {'devices': [dict(base['devices'][0], name='Desk Fan')], 'locations': base['locations']},
            'git',
        )
        b = propose(
            g,
            base,
            {'devices': [dict(base['devices'][0], limit=80)], 'locations': base['locations']},
            'sqlite',
        )
        publish(self.path, [a])
        publish(self.path, [b])
        self.assertEqual(
            current(self.path)[1]['devices'][0], {'id': 1, 'name': 'Desk Fan', 'location_id': 1, 'limit': 80}
        )
        g, base = current(self.path)
        one = propose(
            g,
            base,
            {'devices': [dict(base['devices'][0], limit=81)], 'locations': base['locations']},
            'files',
        )
        other = propose(
            g, base, {'devices': [dict(base['devices'][0], limit=82)], 'locations': base['locations']}, 'git'
        )
        publish(self.path, [one])
        with self.assertRaises(ValueError):
            publish(self.path, [other])

    def test_serialized_races(self):
        p = self.proposal(limit=75)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: publish(self.path, [p]), range(2)))
        self.assertEqual(current(self.path)[0], 1)
        self.assertTrue(all(r[0] == 1 for r in results))


if __name__ == '__main__':
    unittest.main()
