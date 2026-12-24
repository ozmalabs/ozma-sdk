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

    def test_request_id_is_local_to_caller(self):
        self.seed()
        try:
            with self.assertRaisesRegex(Refused, '^not_found$'):
                self.store.receipt('b', 'id')
        except KeyError as exc:
            if exc.args != (('b', 'id'),):
                raise
            self.fail('missing caller receipt leaked an internal lookup error')
        try:
            second = self.store.commit('b', 'id', 'other', None, b'y')
        except Refused as exc:
            if str(exc) != 'conflict':
                raise
            self.fail('request ID collided with a different caller')
        self.assertEqual(second, ('committed', '2'))
        self.assertEqual(self.store.receipt('a', 'id'), ('committed', '1'))
        self.assertEqual(self.store.receipt('b', 'id'), second)
        try:
            retry = self.store.commit('b', 'id', 'other', None, b'y')
        except Refused as exc:
            if str(exc) != 'conflict':
                raise
            self.fail('exact retry conflicted for the second caller')
        self.assertEqual(retry, second)

    def test_retry_media_type_conflict(self):
        self.seed()
        with self.assertRaisesRegex(Refused, '^conflict$'):
            self.store.commit('a', 'id', 'item', None, b'x', media_type='application/octet-stream')
        self.seed()

    def test_retry_expected_revision_conflict(self):
        self.seed()
        with self.assertRaisesRegex(Refused, '^conflict$'):
            self.store.commit('a', 'id', 'item', '1', b'x')
        self.seed()

    def test_retry_item_conflict(self):
        self.seed()
        with self.assertRaisesRegex(Refused, '^conflict$'):
            self.store.commit('a', 'id', 'other', None, b'x')
        self.seed()
        self.assertEqual(self.store.page('a', None), ((('item', '1'),), None))
        self.assertEqual(self.store.commit('a', 'next', 'other', None, b'x'), ('committed', '2'))

    def test_exact_retry_after_revocation(self):
        self.seed()
        self.store.authorize = lambda *_: False
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.commit('a', 'id', 'item', None, b'x')
        self.store.authorize = lambda *_: True
        try:
            self.seed()
        except Refused as exc:
            self.fail(f'authorized replay failed after restoring access: {exc}')

    def test_retry_preserves_newer_head(self):
        self.seed()
        self.assertEqual(self.store.commit('a', 'next', 'item', '1', b'y'), ('committed', '2'))
        try:
            self.seed()
        except Refused as exc:
            self.fail(f'exact retry failed after update: {exc}')
        self.assertEqual(self.store.page('a', None), ((('item', '2'),), None))
        self.assertEqual(self.store.commit('a', 'last', 'item', '2', b'z'), ('committed', '3'))

    def test_quota_retry_has_no_write(self):
        self.seed()
        args = ('a', 'limited', 'item', '1', b'y')
        self.assertEqual(self.store.commit(*args, quota=True), ('quota', None))
        try:
            self.assertEqual(self.store.commit(*args), ('quota', None))
        except Refused as exc:
            self.fail(f'quota replay refused: {exc}')
        self.assertEqual(self.store.page('a', None), ((('item', '1'),), None))
        self.assertEqual(self.store.commit('a', 'next', 'item', '1', b'z'), ('committed', '2'))

    def test_stale_retry_has_no_write(self):
        args = ('a', 'early', 'item', '1', b'y')
        self.assertEqual(self.store.commit(*args), ('stale_revision', None))
        self.seed()
        # The expected revision now exists, but the first rejection is terminal.
        try:
            self.assertEqual(self.store.commit(*args), ('stale_revision', None))
        except Refused as exc:
            self.fail(f'stale replay refused: {exc}')
        self.assertEqual(self.store.page('a', None), ((('item', '1'),), None))
        self.assertEqual(self.store.commit('a', 'next', 'item', '1', b'y'), ('committed', '2'))

    def test_receipt_request_authority(self):
        self.seed()
        self.store.authorize = lambda caller, op, item: (caller, op, item) != ('a', 'lookup', None)
        for request in ('id', 'missing'):
            with self.assertRaisesRegex(Refused, '^denied$'):
                self.store.receipt('a', request)
        self.store.authorize = lambda *_: True
        try:
            self.assertEqual(self.store.receipt('a', 'id'), ('committed', '1'))
            with self.assertRaisesRegex(Refused, '^not_found$'):
                self.store.receipt('a', 'missing')
        except (Refused, KeyError) as exc:
            self.fail(f'receipt lookup after restoring access failed: {exc}')

    def test_rejected_receipt_item_authority(self):
        for status, expected in (('quota', None), ('stale_revision', '1')):
            recorded = (status, None)
            outcome = self.store.commit('a', status, 'item', expected, b'x', quota=(status == 'quota'))
            self.assertEqual(outcome, recorded)
            self.store.authorize = lambda caller, op, item: (caller, op, item) != ('a', 'lookup', 'item')
            with self.assertRaisesRegex(Refused, '^denied$'):
                self.store.receipt('a', status)
            self.store.authorize = lambda *_: True
            try:
                self.assertEqual(self.store.receipt('a', status), recorded)
            except (Refused, KeyError) as exc:
                self.fail(f'rejected receipt lost after restoring access: {exc}')

    def test_conflict_preserves_rejected_receipt(self):
        for status, expected in (('quota', None), ('stale_revision', '1')):
            args = ('a', status, 'item', expected)
            recorded = (status, None)
            self.assertEqual(self.store.commit(*args, b'x', quota=(status == 'quota')), recorded)
            with self.assertRaisesRegex(Refused, '^conflict$'):
                self.store.commit(*args, b'y')
            try:
                self.assertEqual(self.store.receipt('a', status), recorded)
                self.assertEqual(self.store.commit(*args, b'x'), recorded)
            except (Refused, KeyError) as exc:
                self.fail(f'conflict damaged the rejection receipt: {exc}')
            self.assertEqual(self.store.page('a', None), ((), None))

    def test_denied_commit_leaves_request_unused(self):
        self.store.authorize = lambda caller, op, item: op != 'commit'
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.commit('a', 'id', 'item', None, b'x')
        self.store.authorize = lambda *_: True
        try:
            with self.assertRaisesRegex(Refused, '^not_found$'):
                self.store.receipt('a', 'id')
            self.assertEqual(self.store.page('a', None), ((), None))
            self.assertEqual(self.store.commit('a', 'id', 'item', None, b'y'), ('committed', '1'))
            self.assertEqual(self.store.receipt('a', 'id'), ('committed', '1'))
        except (KeyError, Refused) as exc:
            self.fail(f'first authorized commit or receipt lookup failed: {exc}')

    def test_denied_retry_preserves_rejection(self):
        for status, expected in (('quota', None), ('stale_revision', '1')):
            args = ('a', status, 'item', expected, b'x')
            recorded = (status, None)
            self.assertEqual(self.store.commit(*args, quota=(status == 'quota')), recorded)
            self.store.authorize = lambda caller, op, item: op != 'commit'
            try:
                with self.assertRaisesRegex(Refused, '^denied$'):
                    self.store.commit(*args)
            finally:
                self.store.authorize = lambda *_: True
            try:
                self.assertEqual(self.store.receipt('a', status), recorded)
                self.assertEqual(self.store.commit(*args), recorded)
            except (KeyError, Refused) as exc:
                self.fail(f'denied retry damaged the original receipt: {exc}')
            self.assertEqual(self.store.page('a', None), ((), None))

    def test_denied_change_precedes_rejection_conflict(self):
        for status, expected in (('quota', None), ('stale_revision', '1')):
            args = ('a', status, 'item', expected)
            recorded = (status, None)
            self.assertEqual(self.store.commit(*args, b'x', quota=(status == 'quota')), recorded)
            self.store.authorize = lambda caller, op, item: op != 'commit'
            try:
                with self.assertRaisesRegex(Refused, '^denied$'):
                    self.store.commit(*args, b'y')
            finally:
                self.store.authorize = lambda *_: True
            with self.assertRaisesRegex(Refused, '^conflict$'):
                self.store.commit(*args, b'y')
            try:
                self.assertEqual(self.store.receipt('a', status), recorded)
            except (KeyError, Refused) as exc:
                self.fail(f'original receipt lost after changed retry: {exc}')
            self.assertEqual(self.store.page('a', None), ((), None))

    def test_rejected_receipts_are_local_to_caller(self):
        for status, expected in (('quota', None), ('stale_revision', '1')):
            recorded = (status, None)
            self.assertEqual(self.store.commit('a', status, 'item', expected, b'x',
                                               quota=(status == 'quota')), recorded)
            try:
                with self.assertRaisesRegex(Refused, '^not_found$'):
                    self.store.receipt('other', status)
                self.assertEqual(self.store.receipt('a', status), recorded)
            except (KeyError, Refused) as exc:
                self.fail(f'rejected receipt lookup failed: {exc}')

    def test_rejection_does_not_reserve_another_callers_request(self):
        for status, expected, revision in (('quota', None, '1'), ('stale_revision', 'missing', '2')):
            recorded = (status, None)
            self.assertEqual(self.store.commit('a', status, status, expected, b'x',
                                               quota=(status == 'quota')), recorded)
            try:
                accepted = ('committed', revision)
                self.assertEqual(self.store.commit('b', status, status, None, b'y'), accepted)
                self.assertEqual(self.store.receipt('a', status), recorded)
                self.assertEqual(self.store.receipt('b', status), accepted)
            except (KeyError, Refused) as exc:
                self.fail(f'request ID collision after rejection: {exc}')

    def test_receipts_are_local_to_collection(self):
        def allow(*_):
            return True

        first = Collection(allow, lambda _: 1)
        second = Collection(allow, lambda _: 1)
        rejected = ('quota', None)
        committed = ('committed', '1')
        self.assertEqual(first.commit('a', 'id', 'item', None, b'x', quota=True), rejected)
        try:
            with self.assertRaisesRegex(Refused, '^not_found$'):
                second.receipt('a', 'id')
            self.assertEqual(second.commit('a', 'id', 'item', None, b'y'), committed)
            self.assertEqual(first.receipt('a', 'id'), rejected)
            self.assertEqual(second.receipt('a', 'id'), committed)
        except (KeyError, Refused) as exc:
            self.fail(f'receipt crossed a collection boundary: {exc}')

    def test_cursor_is_local_to_collection(self):
        def allow(*_):
            return True

        first = Collection(allow, lambda _: 1)
        second = Collection(allow, lambda _: 1)
        first.commit('a', 'one', 'first', None, b'x')
        first.commit('a', 'two', 'second', None, b'y')
        rows, cursor = first.page('a', None)
        self.assertEqual(rows, (('first', '1'),))
        self.assertIsNotNone(cursor)
        with self.assertRaisesRegex(Refused, '^cursor_invalid$'):
            second.page('a', None, cursor=cursor)
        self.assertEqual(first.page('a', None, cursor=cursor), ((('second', '2'),), None))

    def test_simultaneous_collection_cursors(self):
        stores = [Collection(lambda *_: True, lambda _: 1) for _ in range(2)]
        cursors = []
        for prefix, store in zip(('left', 'right'), stores):
            store.commit('a', 'one', prefix + '1', None, b'x')
            store.commit('a', 'two', prefix + '2', None, b'y')
            rows, cursor = store.page('a', 'text/plain')
            self.assertEqual(rows, ((prefix + '1', '1'),))
            self.assertIsNotNone(cursor)
            cursors.append(cursor)
        for index, store in enumerate(stores):
            with self.assertRaisesRegex(Refused, '^cursor_invalid$'):
                store.page('a', 'text/plain', cursor=cursors[1 - index])
        for prefix, store, cursor in zip(('left', 'right'), stores, cursors):
            self.assertIsInstance(cursor, str)
            self.assertTrue(cursor)
            self.assertEqual(store.page('a', 'text/plain', cursor=cursor),
                             (((prefix + '2', '2'),), None))
