# SPDX-License-Identifier: MIT
import json
import unittest
from unittest.mock import Mock

from ozma_sdk.delta_journal import EtcdJournal
from ozma_sdk.delta_lease import Lease


class EtcdJournalConformance(unittest.TestCase):
    def setUp(self):
        self.leases = Mock()
        self.leases._b64.side_effect = lambda value: __import__('base64').b64encode(value.encode()).decode()
        self.leases._unb64.side_effect = lambda value: __import__('base64').b64decode(value).decode()
        self.journal = EtcdJournal(self.leases, 'run/1')
        self.lease = Lease('workflow:run/1', 'owner', 12, 999999999999999999, '34:secret')

    def test_missing_and_existing_reads(self):
        self.leases._post.return_value = {'kvs': []}
        self.assertEqual(self.journal.read(), (0, None))
        state = {'step': 2}
        self.leases._post.return_value = {
            'kvs': [{'mod_revision': '8', 'value': self.leases._b64(json.dumps(state))}]
        }
        self.assertEqual(self.journal.read(), (8, state))

    def test_commit_is_fenced_by_revision_and_lease(self):
        self.leases._post.return_value = {'succeeded': True, 'header': {'revision': '13'}}
        self.assertEqual(self.journal.commit(8, {'step': 3}, self.lease), 13)
        path, txn = self.leases._post.call_args.args
        self.assertEqual(path, '/v3/kv/txn')
        self.assertEqual(txn['compare'][0], {'key': self.journal.key, 'target': 'MOD', 'mod_revision': '8'})
        self.assertEqual([item['target'] for item in txn['compare'][1:]], ['CREATE', 'MOD', 'VALUE', 'LEASE'])
        put = txn['success'][0]['request_put']
        self.assertNotIn('lease', put)
        self.assertEqual(json.loads(self.leases._unb64(put['value'])), {'step': 3})

    def test_initial_compare_and_rejections(self):
        self.leases._post.return_value = {'succeeded': False}
        with self.assertRaises(ValueError):
            self.journal.commit(0, {}, self.lease)
        self.assertEqual(self.leases._post.call_args.args[1]['compare'][0]['target'], 'VERSION')
        with self.assertRaises(ValueError):
            self.journal.commit(0, {'bad': float('nan')}, self.lease)
        with self.assertRaises(ValueError):
            self.journal.commit(0, {}, Lease('other', 'owner', 1, 0, '1:x'))


if __name__ == '__main__':
    unittest.main()
