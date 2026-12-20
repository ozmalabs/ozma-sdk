# SPDX-License-Identifier: MIT
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ozma_sdk.ozma_delta import Conflict, Document


class Coauthor(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'shared.db'
        self.now = 0
        self.doc = Document(self.path, '🌱 one two', clock=lambda: self.now)
        self.a = self.doc.join('Alice')
        self.b = self.doc.join('Bob', review=True)

    def test_presence(self):
        self.doc.presence(self.a, 0, 2, 5)
        alice, bob = self.doc.state(self.b)['people']
        self.assertEqual(alice, {'name': 'Alice', 'start': 2, 'end': 5, 'me': False})
        self.assertTrue(bob['me'])
        self.now = 25
        self.doc.state(self.b)
        self.now = 31
        self.assertEqual(self.doc.state(self.b)['people'], [bob])
        with self.assertRaises(PermissionError):
            self.doc.state(self.a)
        self.doc.leave(self.b)
        with self.assertRaises(PermissionError):
            self.doc.state(self.b)

    def test_review_and_rebase(self):
        self.doc.presence(self.a, 0, 6, 9)
        self.doc.edit(self.a, 0, 6, 9, 'three')
        s = self.doc.edit(self.b, 0, 2, 5, 'first')
        self.assertEqual(s['text'], '🌱 one two')
        s = self.doc.review(self.b, 0, 2, 'accepted')
        self.assertEqual(s['people'][0]['start'], 8)
        self.assertEqual(s['changes'][0]['start'], 8)
        with self.assertRaises(Conflict):
            self.doc.edit(self.a, 0, 2, 5, 'stale', False)
        s = self.doc.review(self.b, 1, 1, 'accepted')
        self.assertEqual(s['text'], '🌱 first three')
        new = Document(self.path)
        s = new.state(new.join('Carol'))
        self.assertEqual(len(s['people']), 1)
        c = s['changes'][0]
        self.assertEqual(
            (c['author'], c['reviewer'], c['before'], c['applied_revision']), ('Alice', 'Bob', 'two', 2)
        )

    def test_overlap_and_permissions(self):
        self.doc.edit(self.a, 0, 2, 5, '')
        with self.assertRaises(PermissionError):
            self.doc.review(self.a, 0, 1, 'accepted')
        s = self.doc.edit(self.b, 0, 3, 4, '!', False)
        self.assertEqual(s['changes'][0]['status'], 'conflicted')
        with self.assertRaises(Conflict):
            self.doc.review(self.b, 1, 1, 'accepted')
        s = self.doc.review(self.b, 1, 1, 'rejected')
        self.assertEqual(s['text'], '🌱 o!e two')
        self.assertEqual(s['changes'][0]['status'], 'rejected')
        with self.assertRaises(PermissionError):
            self.doc.edit(self.doc.join('Reader', edit=False), 1, 0, 0, 'x')

    def test_contract_and_mandatory_tracking(self):
        path = self.path.with_name('strict.db')
        doc = Document(path, 'valid', tracking=True, validate=lambda text: bool(text))
        user = doc.join('Alice', review=True)
        with self.assertRaises(PermissionError):
            doc.edit(user, 0, 0, 5, '', False)
        doc.edit(user, 0, 0, 5, '')
        with self.assertRaises(ValueError):
            doc.review(user, 0, 1, 'accepted')
        self.assertEqual(doc.state(user)['changes'][0]['status'], 'pending')
        with self.assertRaises(ValueError):
            Document(path, tracking=True)

    def test_stale_splice_and_thread(self):
        s = self.doc.comment(self.a, 0, 6, 9, 'why?')
        self.assertEqual((s['revision'], s['sequence']), (0, 1))
        self.doc.splice(self.b, 0, 0, 0, '', 'Hi ', False)
        s = self.doc.splice(self.a, 0, 2, 5, 'one', '1', False)
        self.assertEqual(s['text'], 'Hi 🌱 1 two')
        self.assertEqual(s['threads'][0]['start'], 7)
        with self.assertRaises(Conflict):
            self.doc.splice(self.b, 0, 3, 4, 'n', 'N', False)
        self.doc.reply(self.b, 2, 1, 'because')
        self.doc.resolve(self.a, 2, 1, True)
        self.doc.splice(self.b, 2, 7, 10, 'two', '2', False)
        reopened = Document(self.path)
        thread = reopened.state(reopened.join('C'))['threads'][0]
        self.assertEqual(thread['quote'], 'two')
        self.assertTrue(thread['detached'] and thread['resolved'])
        self.assertEqual(thread['messages'][1]['body'], 'because')

    def test_bulk_approval_contract_and_conflict(self):
        doc = Document(self.path.with_name('pair.db'), 'aa', validate=lambda text: text[0] == text[1])
        a = doc.join('A', review=True)
        doc.edit(a, 0, 0, 1, 'b')
        doc.edit(a, 0, 1, 2, 'b')
        with self.assertRaises(ValueError):
            doc.review_many(a, 0, [1], 'accepted')
        self.assertEqual(doc.review_many(a, 0, [1, 2], 'accepted')['text'], 'bb')
        doc.edit(a, 2, 0, 2, 'cc')
        doc.edit(a, 2, 0, 2, 'dd')
        original = doc.state(a)
        with self.assertRaises(Conflict):
            doc.review_many(a, 2, [3, 4], 'accepted')
        self.assertEqual(doc.state(a), original)

    def test_concurrent_review(self):
        self.doc.edit(self.a, 0, 0, 0, 'Intro ')

        def decide(token):
            try:
                return self.doc.review(token, 0, 1, 'accepted')['revision']
            except Conflict:
                return 0

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(decide, [self.b, self.doc.join('C', review=True)])), 1)
        self.assertEqual(self.doc.state(self.a)['text'], 'Intro 🌱 one two')
