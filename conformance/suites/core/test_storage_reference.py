# SPDX-License-Identifier: MIT
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools'))
from storage_reference import Collection, Refused


class StorageReference(unittest.TestCase):
    def setUp(self):
        self.denied = set()
        self.store = Collection(lambda caller, op, item: (caller, op, item) not in self.denied)
        _, self.first = self.store.commit('alice', 'first', 'doc', None, b'A')

    def test_pinned_and_follow(self):
        pinned, _ = self.store.open('alice', 'doc', revision=self.first)
        follow, _ = self.store.open('alice', 'doc')
        _, second = self.store.commit('alice', 'second', 'doc', self.first, b'B')
        self.assertEqual(self.store.read('alice', pinned), (self.first, b'A'))
        self.assertEqual(self.store.read('alice', follow), (second, b'B'))
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.read('bob', pinned)
        self.denied.add(('alice', 'read', 'doc'))
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.read('alice', follow)

    def test_replay_and_lookup(self):
        self.assertEqual(self.store.commit('alice', 'first', 'doc', None, b'A', quota=True),
                         ('committed', self.first))
        for status, base, quota in [('stale_revision', None, False), ('quota', self.first, True)]:
            with self.subTest(status=status):
                self.assertEqual(self.store.commit('alice', status, 'doc', base, b'B', quota=quota), (status, None))
                self.assertEqual(self.store.receipt('alice', status), (status, None))
                self.assertEqual(self.store.commit('alice', status, 'doc', base, b'B'), (status, None))
        with self.assertRaisesRegex(Refused, '^conflict$'):
            self.store.commit('alice', 'first', 'doc', None, b'changed')
        self.denied.add(('alice', 'commit', 'doc'))
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.commit('alice', 'first', 'doc', None, b'changed')
        self.denied.add(('alice', 'lookup', 'doc'))
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.receipt('alice', 'first')

    def test_cursor_scope_and_snapshot(self):
        _, second = self.store.commit('alice', 'next', 'doc2', None, b'B')
        hits, cursor = self.store.page('alice', 'text/plain', 'policy-1')
        self.assertEqual(hits, (('doc', self.first),))
        self.assertIsNotNone(cursor)
        self.store.commit('alice', 'change', 'doc2', second, b'C')
        self.assertEqual(self.store.page('alice', 'text/plain', 'policy-1', cursor=cursor), ((('doc2', second),), None))
        for caller, media_type, epoch in [('bob', 'text/plain', 'policy-1'), ('alice', None, 'policy-1'),
                                          ('alice', 'text/plain', 'policy-2')]:
            with self.assertRaisesRegex(Refused, '^cursor_invalid$'):
                self.store.page(caller, media_type, epoch, cursor=cursor)
        self.denied.add(('alice', 'read', 'doc2'))
        with self.assertRaisesRegex(Refused, '^cursor_invalid$'):
            self.store.page('alice', 'text/plain', 'policy-1', cursor=cursor)
