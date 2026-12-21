# SPDX-License-Identifier: MIT
"""Reference-model checks only. No persistence or crash guarantee."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools'))
from storage_reference import Collection, Refused


class ReceiptRecovery(unittest.TestCase):
    owner = ('home', 'alice', 'first')
    other = ('home', 'alice', 'second')

    def first_write(self):
        store = Collection(lambda *_: True, lambda _: 1)
        try:
            # Deliberately discard the reply. Recover using only public operations.
            store.commit(self.owner, 'r', 'doc', None, b'A')
        except KeyError as exc:
            if exc.args != ((self.owner, 'r'),):
                raise
            self.fail('first commit attempted to read a nonexistent receipt')
        return store

    def test_lost_reply_and_retry(self):
        store = self.first_write()
        try:
            receipt = store.receipt(self.owner, 'r')
        except Refused as exc:
            if str(exc) != 'not_found':
                raise
            self.fail('first receipt not found')
        self.assertEqual(receipt, ('committed', '1'))
        try:
            retry = store.commit(self.owner, 'r', 'doc', None, b'A')
        except Refused as exc:
            if str(exc) != 'conflict':
                raise
            self.fail('exact retry conflicted')
        self.assertEqual(retry, receipt)
        with self.assertRaisesRegex(Refused, '^conflict$'):
            store.commit(self.owner, 'r', 'doc', None, b'B')
        self.assertEqual(store.receipt(self.owner, 'r'), receipt)
        self.assertEqual(store.commit(self.owner, 'next', 'doc', '1', b'C'), ('committed', '2'))
        self.assertEqual(store.commit(self.owner, 'r', 'doc', None, b'A'), receipt)
        self.assertEqual(store.page(self.owner, None), ((('doc', '2'),), None))

    def test_handle_belongs_to_original_instance(self):
        store = self.first_write()
        try:
            handle, revision = store.open(self.owner, 'doc')
        except Refused as exc:
            if str(exc) != 'unavailable':
                raise
            self.fail('committed document unavailable')
        self.assertEqual(revision, '1')
        with self.assertRaisesRegex(Refused, '^denied$'):
            store.read(self.other, handle)
        self.assertEqual(store.read(self.owner, handle), ('1', b'A'))
