# SPDX-License-Identifier: MIT
"""Boundary cases for the in-memory storage reference model."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools'))
from storage_reference import Collection, Refused


class StorageSupplement(unittest.TestCase):
    def setUp(self):
        self.store = Collection(lambda *_: True, lambda _: 1)

    def seed(self):
        self.assertEqual(self.store.commit('a', 'id', 'item', None, b'x'), ('committed', '1'))

    def test_terminal_cursor(self):
        self.assertEqual(self.store.page('a', None), ((), None))
        self.seed()
        self.assertEqual(self.store.page('a', None), ((('item', '1'),), None))

    def test_final_page(self):
        self.seed()
        self.store.commit('a', 'two', 'next', None, b'y')
        rows, cursor = self.store.page('a', None)
        self.assertEqual(rows, (('item', '1'),))
        self.assertIsNotNone(cursor)
        self.assertEqual(self.store.page('a', None, cursor=cursor), ((('next', '2'),), None))

    def test_conflict(self):
        self.seed()
        with self.assertRaisesRegex(Refused, '^conflict$'):
            self.store.commit('a', 'id', 'item', None, b'y')

    def test_stale(self):
        self.assertEqual(self.store.commit('a', 'id', 'item', 'old', b'x'), ('stale_revision', None))

    def test_receipt(self):
        self.seed()
        try:
            result = self.store.receipt('a', 'id')
        except Refused as exc:
            if str(exc) != 'not_found':
                raise
            self.fail('committed receipt missing for original caller')
        self.assertEqual(result, ('committed', '1'))

    def test_unavailable(self):
        with self.assertRaisesRegex(Refused, '^unavailable$'):
            self.store.open('a', 'item', revision='absent')

    def test_caller(self):
        self.seed()
        try:
            handle, _ = self.store.open('a', 'item')
        except Refused as exc:
            if str(exc) != 'unavailable':
                raise
            self.fail('committed item unavailable to original caller')
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.read('b', handle)
