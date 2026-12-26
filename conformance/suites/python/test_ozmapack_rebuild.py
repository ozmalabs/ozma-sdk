# SPDX-License-Identifier: MIT
"""Read-only preparation of a single explicitly selected missing piece."""

import unittest

from ozma_sdk.ozmapack import CHUNK, _leaf
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup, leaf_reader
from ozma_sdk.ozmapack_rebuild import prepare_missing_piece


def group(name):
    return XorGroup(name, (name + '/0', name + '/1', name + '/p'))


class MissingPiece(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def recover(self, raw, plan, target, *, missing=(), bad=None, denied=(), **opts):
        key = _leaf(raw)
        pieces = prepare_leaf(key, raw, plan=plan)
        self.calls.clear()

        def fetch(loc, size):
            self.assertNotEqual(loc, target)  # target deliberately still present
            self.calls.append(loc)
            self.assertEqual(size, len(pieces[loc]))
            if loc in denied:
                raise PermissionError('source denied')
            if loc in missing:
                raise Unavailable('missing')
            return (bad or {}).get(loc, pieces[loc])

        opts.setdefault('authorize', lambda k: k == key)
        result = prepare_missing_piece(key, plan=plan, location=target, fetch=fetch, **opts)
        self.assertIs(type(result), bytes)
        self.assertEqual(result, pieces[target])
        return result

    def test_odd_tail_known_bytes_and_slot_order(self):
        g = group('a')
        plan = LeafPlan(5, groups=(g,))
        for target, expected in zip(g.slots, (b'abc', b'de\0', b'\x05\x07c')):
            self.assertEqual(self.recover(b'abcde', plan, target), expected)
            self.assertEqual(self.calls, [slot for slot in g.slots if slot != target])

    def test_boundaries_and_reuse_in_reader(self):
        g = group('g')
        for size in (0, 1, 2, 4095, 4096, CHUNK - 1, CHUNK):
            raw = bytes(i % 251 for i in range(size))
            plan = LeafPlan(size, groups=(g,))
            parity = self.recover(raw, plan, g.slots[2])
            self.assertEqual(len(parity), (size + 1) // 2)
            # A separate read has only D0 and the prepared parity.
            available = {g.slots[0]: raw[:len(parity)], g.slots[2]: parity}

            def fetch(loc, n):
                if loc not in available:
                    raise Unavailable()
                return available[loc]

            read = leaf_reader(authorize=lambda _: True, plan=lambda _: plan, fetch=fetch)
            self.assertEqual(read(_leaf(raw)), raw)

    def test_replica_from_copy_or_group(self):
        raw = b'abcde'
        plan = LeafPlan(5, ('target', 'other'), (group('x'),))
        self.assertEqual(self.recover(raw, plan, 'target'), raw)
        self.assertEqual(self.calls, ['other'])
        self.assertEqual(self.recover(raw, plan, 'target', missing={'other', 'x/0'}), raw)
        self.assertEqual(self.calls, ['other', 'x/0', 'x/1', 'x/p'])
        self.assertEqual(self.recover(raw, plan, 'x/p'), b'\x05\x07c')
        self.assertEqual(self.calls, ['target'])

    def test_distinct_groups_do_not_pool(self):
        plan = LeafPlan(5, groups=(group('a'), group('b')))
        with self.assertRaises(Unavailable):
            self.recover(b'abcde', plan, 'a/p', missing={'a/1', 'b/0', 'b/p'})
        self.assertEqual(self.calls, ['a/0', 'a/1', 'b/0', 'b/1', 'b/p'])
        self.recover(b'abcde', plan, 'a/p', missing={'a/1', 'b/0'})
        self.assertEqual(self.calls, ['a/0', 'a/1', 'b/0', 'b/1', 'b/p'])

    def test_corruption_and_insufficient_sources(self):
        plan = LeafPlan(5, ('wrong',), (group('a'),))
        for value in (b'ab', b'bad', b'abcd'):
            with self.assertRaises(Unavailable):
                self.recover(b'abcde', plan, 'a/p', bad={'wrong': b'xxxxx', 'a/0': value})
        self.recover(b'abcde', plan, 'a/p', bad={'wrong': b'xxxxx'})
        with self.assertRaises(Unavailable):
            self.recover(b'abcde', LeafPlan(5, ('sole',)), 'sole')
        self.assertEqual(self.calls, [])
        with self.assertRaises(Unavailable):
            self.recover(b'abcde', plan, 'a/p', missing={'wrong', 'a/0'})

    def test_denial_and_budget_are_terminal(self):
        plan = LeafPlan(5, ('first', 'target', 'second'), (group('a'),))
        for value in (False, None, 1):
            with self.assertRaises(PermissionError):
                self.recover(b'abcde', plan, 'target', authorize=lambda _: value)
            self.assertEqual(self.calls, [])
        with self.assertRaises(PermissionError):
            self.recover(b'abcde', plan, 'target', denied={'first'})
        self.assertEqual(self.calls, ['first'])
        grants = iter((True, True, False))
        with self.assertRaises(PermissionError):
            self.recover(b'abcde', plan, 'target', missing={'first'}, authorize=lambda _: next(grants))
        self.assertEqual(self.calls, ['first'])
        opts = dict(missing={'first'}, bad={'second': b'12345'})
        with self.assertRaisesRegex(Unavailable, 'budget'):
            self.recover(b'abcde', plan, 'target', max_fetches=3, **opts)
        self.assertEqual(self.calls, ['first', 'second', 'a/0'])
        self.recover(b'abcde', plan, 'target', max_fetches=4, **opts)
        self.assertEqual(self.calls, ['first', 'second', 'a/0', 'a/1'])

    def test_validate_before_callbacks(self):
        valid = LeafPlan(1, ('x', 'y'))
        key = _leaf(b'x')
        for plan, target in ((valid, 'unknown'), (valid, None), (None, 'x'), (LeafPlan(1), 'x'),
                             (LeafPlan(1, ('x', 'x')), 'x'), (LeafPlan(True, ('x',)), 'x'),
                             (LeafPlan(CHUNK + 1, ('x',)), 'x'),
                             (LeafPlan(1, ('x',), (XorGroup('g', ('a', None, 'p')),)), 'x'),
                             (LeafPlan(1, ('g/0',), (group('g'),)), 'g/0'),
                             (LeafPlan(1, ('x',), (group('g'), group('g'))), 'x'),
                             (LeafPlan(1, tuple(map(str, range(33)))), '0')):
            with self.assertRaises(ValueError):
                prepare_missing_piece(key, plan=plan, location=target, authorize=self.fail, fetch=self.fail)
        for bad in (None, b'x', key.upper(), key[:-1], 'z' * 64):
            with self.assertRaises(ValueError):
                prepare_missing_piece(bad, plan=valid, location='x', authorize=self.fail, fetch=self.fail)
        for budget in (True, 0, 33):
            with self.assertRaises(ValueError):
                prepare_missing_piece(key, plan=valid, location='x', authorize=self.fail, fetch=self.fail,
                                      max_fetches=budget)

    def test_exact_digest_and_length(self):
        for key, n in ((_leaf(b'abcdf'), 5), (_leaf(b'abcde'), 4)):
            with self.assertRaises(Unavailable):
                prepare_missing_piece(key, plan=LeafPlan(n, ('a', 'b')), location='a',
                                      authorize=lambda _: True, fetch=lambda *_: b'abcde')


if __name__ == '__main__':
    unittest.main()
