# SPDX-License-Identifier: MIT
"""Leaf preparation and thin reader interoperability tests."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType

from ozma_sdk.ozmapack import CHUNK, PAGE, Package, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_protection import assess_resource
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup, leaf_reader
from ozma_sdk.ozmapack_requirements import Request


def group(name):
    return XorGroup(name, (name + '/0', name + '/1', name + '/p'))


def provider(plans, storage, missing):
    def fetch(location, length):
        if location in missing:
            raise Unavailable('simulated loss')
        data = storage[location]
        if len(data) != length:
            raise AssertionError('unexpected requested length')
        return data

    return leaf_reader(authorize=lambda key: key in plans, plan=plans.__getitem__, fetch=fetch)


class Preparation(unittest.TestCase):
    def test_exact_pieces_and_immutable_result(self):
        raw = b'abcde'
        plan = LeafPlan(5, ('first', 'second'), (group('x'), group('y')))
        pieces = prepare_leaf(_leaf(raw), raw, plan=plan)
        self.assertEqual(pieces, {'first': raw, 'second': raw, 'x/0': b'abc', 'x/1': b'de\0',
                                  'x/p': b'\x05\x07c', 'y/0': b'abc', 'y/1': b'de\0', 'y/p': b'\x05\x07c'})
        self.assertIsInstance(pieces, MappingProxyType)
        self.assertTrue(all(type(value) is bytes for value in pieces.values()))
        with self.assertRaises(TypeError):
            pieces['first'] = b'other'
        with self.assertRaises(TypeError):
            pieces['x/0'][0] = 0
        self.assertEqual(prepare_leaf(_leaf(raw), raw, plan=plan), pieces)

    def test_length_boundaries_and_single_losses(self):
        g = group('only')
        for n in (0, 1, 2, 3, PAGE - 1, PAGE, CHUNK - 1, CHUNK):
            raw = bytes(i % 251 for i in range(n))
            key = _leaf(raw)
            plan = LeafPlan(n, groups=(g,))
            pieces = prepare_leaf(key, raw, plan=plan)
            self.assertEqual([len(pieces[k]) for k in g.slots], [(n + 1) // 2] * 3)
            for lost in g.slots:
                with self.subTest(length=n, missing=lost):
                    self.assertEqual(provider({key: plan}, pieces, {lost})(key), raw)
            with self.assertRaises(Unavailable):
                provider({key: plan}, pieces, set(g.slots[:2]))(key)

    def test_groups_stay_independent(self):
        raw = b'single leaf'
        key = _leaf(raw)
        plan = LeafPlan(len(raw), ('copy',), (group('a'), group('b')))
        pieces = prepare_leaf(key, raw, plan=plan)
        missing = {'copy', 'a/1', 'a/p', 'b/0', 'b/p'}
        read = provider({key: plan}, pieces, missing)
        with self.assertRaises(Unavailable):
            read(key)  # D0 from a and D1 from b must not combine.
        missing.remove('b/p')
        self.assertEqual(read(key), raw)
        self.assertEqual(len(pieces), 7)

    def test_prepared_parity_beyond_default_fetch_budget(self):
        raw = b'odd'
        key = _leaf(raw)
        copies = tuple(f'copy-{i}' for i in range(6))
        g = group('tail')
        plan = LeafPlan(len(raw), copies, (g,))
        pieces = prepare_leaf(key, raw, plan=plan)
        calls = []

        def fetch(location, length):
            calls.append(location)
            self.assertEqual(len(pieces[location]), length)
            if location in copies or location == g.slots[0]:
                raise Unavailable('simulated loss')
            return pieces[location]

        def read(spec, **options):
            calls.clear()
            return leaf_reader(authorize=lambda k: k == key, plan=lambda k: spec, fetch=fetch, **options)(key)

        with self.assertRaisesRegex(Unavailable, 'budget'):
            read(plan)
        self.assertEqual(tuple(calls), copies + g.slots[:2])
        self.assertEqual(read(plan, max_fetches=9), raw)
        self.assertEqual(tuple(calls), copies + g.slots)
        known = XorGroup(g.identity, (None, *g.slots[1:]))
        self.assertEqual(read(LeafPlan(len(raw), copies, (known,))), raw)
        self.assertEqual(tuple(calls), copies + g.slots[1:])

    def test_maximum_plan_and_no_implicit_copies(self):
        data = bytes(CHUNK)
        locations = tuple(str(i) for i in range(32))
        full = prepare_leaf(_leaf(data), data, plan=LeafPlan(CHUNK, locations))
        self.assertEqual(set(full), set(locations))
        self.assertEqual(sum(map(len, full.values())), 32 * CHUNK)
        one = LeafPlan(CHUNK, ('sole',))
        result = prepare_leaf(_leaf(data), data, plan=one)
        self.assertEqual(dict(result), {'sole': data})
        with self.assertRaises(Unavailable):
            provider({_leaf(data): one}, result, {'sole'})(_leaf(data))

    def test_invalid_plans_and_inputs(self):
        raw = b'abc'
        key = _leaf(raw)
        good = LeafPlan(3, ('only',))
        with self.assertRaises(TypeError):
            prepare_leaf(key, raw)
        for spec in (None, LeafPlan(3), LeafPlan(True, ('x',)), LeafPlan(-1, ('x',)),
                     LeafPlan(CHUNK + 1, ('x',)), LeafPlan(2, ('x',)), LeafPlan(3, ['x']),
                     LeafPlan(3, ('x', 'x')), LeafPlan(3, (' ',)), LeafPlan(3, (None,)),
                     LeafPlan(3, tuple(str(i) for i in range(33))),
                     LeafPlan(3, ('valid',), (XorGroup('g', ('a', None, 'c')),)),
                     LeafPlan(3, ('g/0',), (group('g'),)),
                     LeafPlan(3, groups=(XorGroup('g', ('a', 'a', 'b')),)),
                     LeafPlan(3, groups=(group('g'), XorGroup('g', ('a', 'b', 'c')))),
                     LeafPlan(3, groups=(group('g'), XorGroup('h', ('g/0', 'b', 'c'))))):
            with self.subTest(plan=spec), self.assertRaises(ValueError):
                prepare_leaf(key, raw, plan=spec)
        for digest, value in ((key, bytearray(raw)), (key, memoryview(raw)), (key, b'abd'),
                              (None, raw), (_leaf(b'other'), raw), (key.upper(), raw)):
            with self.assertRaises(ValueError):
                prepare_leaf(digest, value, plan=good)

    def test_mixed_thin_roundtrip(self):
        with TemporaryDirectory() as tmp:
            source, thin = Path(tmp) / 'source', Path(tmp) / 'thin'
            pages = (b'A' * PAGE, bytes(range(256)) * 16, b'odd-tail!')
            raw = b''.join(pages)
            plans = {_leaf(pages[0]): LeafPlan(PAGE, ('first', 'spare')),
                     _leaf(pages[1]): LeafPlan(PAGE, groups=(group('middle'),)),
                     _leaf(pages[2]): LeafPlan(len(pages[2]), ('tail',), (group('end'),)),
                     _leaf(b''): LeafPlan(0, groups=(group('empty'),))}
            storage = {}

            def collect(key, data):
                pieces = prepare_leaf(key, data, plan=plans[key])
                self.assertTrue(storage.keys().isdisjoint(pieces))
                storage.update(pieces)

            with Package.create(source, package_id='encode-test') as p:
                with p.workspace(expected=p.head) as w:
                    revision = w.put('mixed', raw, layout='paged')
                    w.put('empty', b'')
                point = p.head
                p.thin(thin, publish=collect)
                report = assess_resource(
                    p, p.id, Request(Pin(point, 'mixed', 'native', revision), None),
                    scopes=('ram',), bindings=(), observations=(), now=5, losses=1,
                )
                self.assertEqual(report['recovery'], 'unproven')
                self.assertEqual(set(report['recovery_gaps']),
                                 {p.resolve('mixed').root, *(_leaf(page) for page in pages)})
            source.unlink()
            self.assertEqual(len(storage), 12)
            missing = {'first', 'middle/0', 'tail', 'end/1', 'empty/0'}
            with Package.open(thin, blocks=provider(plans, storage, missing)) as p:
                r = p.resolve('mixed', at=point)
                self.assertEqual(r.revision, revision)
                self.assertEqual(p.db.execute('SELECT hash FROM blocks').fetchall(), [(r.root,)])
                self.assertEqual(r.read(0, len(raw)), raw)
                for pos in (PAGE - 5, PAGE * 2 - 5):
                    self.assertEqual(r.read(pos, 17), raw[pos:pos + 17])
                self.assertEqual(p.resolve('empty').read(0, 1), b'')
                p.verify(expected=point)
                missing.add('middle/p')
                with self.assertRaises(Unavailable):
                    r.read(PAGE - 1, 2)
                self.assertEqual(r.read(2 * PAGE, 32), pages[2])


if __name__ == '__main__':
    unittest.main()
