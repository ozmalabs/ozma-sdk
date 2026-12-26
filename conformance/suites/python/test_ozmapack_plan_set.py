# SPDX-License-Identifier: MIT
"""Per-scope preflight before any preparation or merging of piece maps."""

import unittest
from dataclasses import replace

from ozma_sdk.ozmapack import CHUNK, _leaf
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_plan_set import validate_plan_set
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup, Unavailable, leaf_reader


def group(name):
    return XorGroup(name, (name + '/0', name + '/1', name + '/p'))


class PlanSets(unittest.TestCase):
    def test_mixed_shared_roundtrip(self):
        raw = (b'abcde', b'', b'page' * 1024)
        a, b, c = map(_leaf, raw)
        mixed = LeafPlan(5, ('full',), (group('tail'),))
        entries = [(a, mixed), (b, LeafPlan(0, groups=(group('empty'),))),
                   (c, LeafPlan(4096, ('first', 'second'))), (a, replace(mixed))]
        result = validate_plan_set(entries, scope='batch-1', max_entries=4,
                                   max_locations=9, max_piece_bytes=8206)
        entries.clear()
        self.assertEqual(result.scope, 'batch-1')
        self.assertEqual(list(result.plans), [a, b, c])
        self.assertEqual(result.references, {a: (0, 3), b: (1,), c: (2,)})
        with self.assertRaises(TypeError):
            result.plans[a] = mixed
        with self.assertRaises(TypeError):
            result.references[a] = (0,)
        pieces = {}
        for key, data in zip((a, b, c), raw):
            prepared = prepare_leaf(key, data, plan=result.plans[key])
            self.assertTrue(pieces.keys().isdisjoint(prepared))
            pieces.update(prepared)
        self.assertEqual((result.locations, result.piece_bytes), (9, 8206))
        self.assertEqual(sum(map(len, pieces.values())), result.piece_bytes)

        def fetch(location, length):
            if location in ('full', 'tail/0', 'empty/1', 'first'):
                raise Unavailable()
            self.assertEqual(len(pieces[location]), length)
            return pieces[location]

        read = leaf_reader(authorize=result.plans.__contains__, plan=result.plans.__getitem__, fetch=fetch)
        self.assertEqual(tuple(read(key) for key in result.plans), raw)

    def test_every_location_role_collides_across_digests(self):
        def plan(name, i):
            slots = [name + str(j) for j in range(4)]
            slots[i] = 'shared'
            return LeafPlan(1, (slots[0],), (XorGroup(name, tuple(slots[1:])),))

        for first in range(4):
            for second in range(4):
                with self.subTest(first=first, second=second), self.assertRaisesRegex(ValueError, 'location'):
                    validate_plan_set([(_leaf(b'a'), plan('a', first)), (_leaf(b'b'), plan('b', second))],
                                      scope='one')

    def test_shared_leaf_requires_exact_order_and_identity(self):
        key = _leaf(b'x')
        a, b = group('a'), group('b')
        original = LeafPlan(1, ('first', 'second'), (a, b))
        for changed in (replace(original, length=2), replace(original, copies=('second', 'first')),
                        replace(original, groups=(b, a)), replace(original, groups=(a,)),
                        replace(original, groups=(replace(a, identity='other'), b)),
                        replace(original, groups=(replace(a, slots=a.slots[::-1]), b)),
                        LeafPlan(1, ('unrelated',))):
            with self.assertRaisesRegex(ValueError, 'conflicting shared leaf'):
                validate_plan_set([(key, original), (key, changed)], scope='one')

    def test_distinct_group_instances_and_complete_groups(self):
        a, b = _leaf(b'a'), _leaf(b'b')
        g = group('a')
        reused = XorGroup('a', ('b0', 'b1', 'bp'))
        with self.assertRaisesRegex(ValueError, 'group identity'):
            validate_plan_set([(a, LeafPlan(1, groups=(g,))), (b, LeafPlan(1, groups=(reused,)))],
                              scope='one')
        for bad in (LeafPlan(1), LeafPlan(1, groups=(g, reused)), LeafPlan(1, ('a/0',), (g,)),
                    LeafPlan(1, ('ok',), (XorGroup('g', ('a', None, 'p')),)),
                    LeafPlan(1, tuple(map(str, range(33)))), LeafPlan(True, ('x',)),
                    LeafPlan(CHUNK + 1, ('x',)), None):
            with self.assertRaises(ValueError):
                validate_plan_set([(a, bad)], scope='one')

    def test_invalid_inputs_and_limits(self):
        key = _leaf(b'abc')
        plan = LeafPlan(3, groups=(group('g'),))
        entries = [(key, plan)] * 2
        for scope in (None, '', ' ', 'x' * 257):
            with self.assertRaises(ValueError):
                validate_plan_set(entries, scope=scope)
        for invalid in ([], iter(entries), dict(entries), [(key,)], [[key, plan]],
                        [(key.upper(), plan)], [('x'*64, plan)], [(key[:-1], plan)], [(None, plan)]):
            with self.assertRaises(ValueError):
                validate_plan_set(invalid, scope='one')
        for field, cap, minimum in (('max_entries', 8192, 1), ('max_locations', 65536, 1),
                                   ('max_piece_bytes', 65536 * CHUNK, 0)):
            for value in (True, None, 1.0, minimum-1, cap+1):
                with self.assertRaisesRegex(ValueError, 'invalid plan set limit'):
                    validate_plan_set(entries, scope='one', **{field: value})
        for options in (dict(max_entries=1), dict(max_locations=2), dict(max_piece_bytes=5)):
            with self.assertRaises(ValueError):
                validate_plan_set(entries, scope='one', **options)
        result = validate_plan_set(entries, scope='one', max_entries=2, max_locations=3, max_piece_bytes=6)
        self.assertEqual(result.references[key], (0, 1))

    def test_limits_before_dedup_and_empty_leaf(self):
        entry = (_leaf(b''), LeafPlan(0, ('x',)))
        result = validate_plan_set([entry]*8192, scope='one', max_piece_bytes=0)
        self.assertEqual(result.locations, 1)
        self.assertEqual(len(result.references[entry[0]]), 8192)
        with self.assertRaises(ValueError):
            validate_plan_set([entry]*8193, scope='one')
        with self.assertRaises(ValueError):
            validate_plan_set([entry, (_leaf(b'x'), LeafPlan(1, ('x',)))], scope='one')

    def test_scope_is_local_and_bytes_still_require_verification(self):
        key = _leaf(b'abc')
        for label in ('a', 'b'):
            result = validate_plan_set([(key, LeafPlan(3, ('same',)))], scope=label)
            self.assertEqual(result.scope, label)
            with self.assertRaises(ValueError):
                prepare_leaf(key, b'xyz', plan=result.plans[key])


if __name__ == '__main__':
    unittest.main()
