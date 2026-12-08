# SPDX-License-Identifier: MIT
from pathlib import Path
import json
import sys
import unittest

import rfc8785

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools'))
from storage_reference import Collection, Refused


class StorageReference(unittest.TestCase):
    def setUp(self):
        self.denied = set()
        self.epoch = 'policy-1'
        self.store = Collection(lambda caller, op, item: (caller, op, item) not in self.denied,
                                lambda caller: self.epoch)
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
        with self.assertRaisesRegex(Refused, '^conflict$'):
            self.store.commit('alice', 'first', 'doc', None, b'A', encoding='json')
        self.denied.add(('alice', 'commit', 'doc'))
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.commit('alice', 'first', 'doc', None, b'changed')
        self.denied.add(('alice', 'lookup', 'doc'))
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.receipt('alice', 'first')

    def test_cursor_scope_and_snapshot(self):
        _, second = self.store.commit('alice', 'next', 'doc2', None, b'B')
        self.store.commit('alice', 'hidden', 'a-hidden', None, b'D')
        self.store.commit('alice', 'image', 'a-image', None, b'E', media_type='image/png')
        self.denied.add(('alice', 'read', 'a-hidden'))
        hits, cursor = self.store.page('alice', 'text/plain')
        self.assertEqual(hits, (('doc', self.first),))
        self.assertIsNotNone(cursor)
        self.store.commit('alice', 'change', 'doc2', second, b'C')
        self.assertEqual(self.store.page('alice', 'text/plain', cursor=cursor), ((('doc2', second),), None))
        for caller, media_type in [('bob', 'text/plain'), ('alice', None)]:
            with self.assertRaisesRegex(Refused, '^cursor_invalid$'):
                self.store.page(caller, media_type, cursor=cursor)
        self.epoch = 'policy-2'
        with self.assertRaisesRegex(Refused, '^cursor_invalid$'):
            self.store.page('alice', 'text/plain', cursor=cursor)
        self.epoch = 'policy-1'
        self.denied.add(('alice', 'read', 'doc2'))
        with self.assertRaisesRegex(Refused, '^cursor_invalid$'):
            self.store.page('alice', 'text/plain', cursor=cursor)

    def test_open_of_missing_revision(self):
        with self.assertRaisesRegex(Refused, '^unavailable$'):
            self.store.open('alice', 'doc', revision='absent')

    def test_retry_uses_canonical_json_bytes(self):
        first = rfc8785.dumps(json.loads('{"a":1,"b":[true,"text"]}'))
        equivalent = rfc8785.dumps(json.loads('{ "b": [true, "text"], "a": 1e0 }'))
        changed = rfc8785.dumps(json.loads('{"a":1,"b":["text",true]}'))
        request = ('alice', 'json-write', 'json-doc', None)
        options = {'media_type': 'application/json', 'encoding': 'json'}
        outcome = self.store.commit(*request, first, **options)
        self.assertEqual(outcome[0], 'committed')
        self.assertEqual(self.store.commit(*request, equivalent, **options), outcome)
        with self.assertRaisesRegex(Refused, '^conflict$'):
            self.store.commit(*request, changed, **options)
