# SPDX-License-Identifier: MIT
"""Synthetic attestations only. No real provider or encoding is implied."""

from dataclasses import replace
import hashlib
from itertools import combinations
from types import SimpleNamespace
import unittest

from ozma_sdk.ozmapack_protection import Binding, Fragment, Observation, assess, identify
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from test_ozmapack_layouts import MemoryPack


def binding(name, *domains):
    return Binding(name, 'epoch-1', domains or None, 'topology:' + name, 'fixture', 10, 30)


def fragment(index, group='set-A', k=2, n=3):
    token = hashlib.sha256(f'synthetic:{group}:{index}'.encode()).hexdigest()
    return Fragment(group, 'fixture:any-k/v1', k, n, index, token)


class Protection(unittest.TestCase):
    def setUp(self):
        self.p = MemoryPack()
        self.addCleanup(self.p.close)
        with self.p.workspace(expected=self.p.head) as w:
            self.rev = w.put('data', b'a' * 8192 + b'last', layout='paged')
        self.point = self.p.head
        self.args = dict(at=self.point, expected=self.rev, path=(0,))
        self.target = identify(self.p, 'data', **self.args)
        self.topology = (binding('A', 'rack:1', 'power:X'), binding('B', 'rack:2', 'power:Y'),
                         binding('C', 'rack:3', 'power:Y'), binding('D', 'rack:4', 'power:Z'))

    def obs(self, name, part=None, slot='slot', **changes):
        row = Observation(self.target, name, 'epoch-1', slot, 'durable', 'verified',
                          'proof:' + name + ':' + slot, 'fixture', 10, 30, part)
        return replace(row, **changes)

    def report(self, *rows, losses=1, bindings=None, now=20):
        return assess(self.p, 'data', **self.args, now=now, losses=losses,
                      observations=rows, bindings=self.topology if bindings is None else bindings)

    def test_grouped_wrapper_survival_and_external_payload(self):
        from ozma_sdk.ozmapack_protection import assess_resource
        from ozma_sdk.ozmapack_requirements import Request, Requirement

        with self.p.workspace(expected=self.p.head) as w:
            rev = w.put('grouped', b'tail', layout='grouped')
        pin = Pin(self.p.head, 'grouped', 'native', rev)
        req = Request(pin, Requirement('owner', (('X',),), ()))
        topology = (binding('left', 'X'), binding('right', 'Y'))
        observations, payloads = [], {}
        for path in ((), (0,), (0, 0)):
            block = identify(self.p, 'grouped', at=pin.generation, expected=rev, path=path)
            payloads[block.digest] = self.p.block(block.digest)
            for name in ('left', 'right'):
                observations.append(Observation(block, name, 'epoch-1', block.digest, 'durable',
                    'verified', name + block.digest, 'fixture', 10, 30, None))
        root = observations[0].block
        self.assertEqual(root.height, 2)
        result = assess_resource(self.p, self.p.id, req, scopes=('ram',), bindings=topology,
                                 observations=tuple(observations[1:]), now=20, losses=1)
        self.assertEqual(result['count_gaps'], (root.digest,))
        self.assertEqual(result['recovery'], 'supported')
        self.assertEqual(result['authority'], 'none')
        with self.p.db:
            self.p.db.execute('DELETE FROM blocks')
        fetched = []
        def read(key):
            fetched.append(key)
            return payloads[key]
        self.p.blocks = read
        self.assertEqual(self.p.resolve('grouped').read(0, 4), b'tail')
        self.assertEqual(fetched, [row.block.digest for row in observations[::2]])

    def test_real_leaf_and_branch_no_implicit_placement(self):
        self.assertEqual(self.target.digest, hashlib.sha256(b'\0' + b'a' * 4096).hexdigest())
        sibling = identify(self.p, 'data', **dict(self.args, path=(1,)))
        self.assertEqual(self.target, sibling)
        root = identify(self.p, 'data', at=self.point, expected=self.rev)
        self.assertEqual(root.digest, self.p.resolve('data').root)
        self.assertEqual(root.height, 1)
        self.assertEqual(self.report()['recovery'], 'unproven')
        with self.assertRaisesRegex(ValueError, 'wrong block'):
            self.report(self.obs('A', block=root))
        with self.assertRaisesRegex(ValueError, 'wrong block'):
            self.report(self.obs('A', block=replace(self.target, point='0' * 64)))
        for path in ((True,), (3,), (-1,), (0, 0)):
            with self.assertRaises(ValueError):
                identify(self.p, 'data', **dict(self.args, path=path))

    def test_shared_leaf_does_not_transfer_evidence_to_another_revision(self):
        with self.p.workspace(expected=self.point) as w:
            other = w.put('other', b'a' * 4096)
        pins = [Pin(self.point, 'data', 'native', self.rev), Pin(self.p.head, 'other', 'native', other)]
        inventory = dependencies(self.p, pins)
        self.assertEqual(inventory.blocks[self.target.digest].references, (0, 1))
        self.assertEqual(inventory.roots[1], self.target.digest)
        with self.assertRaisesRegex(ValueError, 'wrong block'):
            assess(self.p, 'other', at=self.p.head, expected=other, bindings=self.topology,
                   observations=(self.obs('A'),), now=20, losses=0)

    def test_mixed_alternatives_and_shared_dependencies(self):
        # B and C both fail with Y. A alone covers that event. B+C cover loss of A.
        rows = (self.obs('A'), self.obs('B', fragment(0)), self.obs('C', fragment(1)))
        before = self.p.db.total_changes
        one = self.report(*rows)
        self.assertEqual((one['recovery'], one['survival'], one['checked']), ('supported', 'supported', 6))
        self.assertIsNone(one['first_gap'])
        two = self.report(*rows, losses=2)
        self.assertEqual(two['requested_losses'], 2)
        self.assertEqual(two['recovery'], 'supported')
        self.assertEqual(two['survival'], 'unproven')
        self.assertEqual(two['first_gap'], ('power:X', 'power:Y'))
        self.assertEqual(self.report(*rows[1:])['first_gap'], ('power:Y',))
        self.assertEqual(self.p.db.total_changes, before)
        self.assertEqual(self.p.head, self.point)

    def test_distinct_indices_per_encoding_instance(self):
        a = self.obs('A', fragment(0))
        duplicate = self.obs('B', fragment(0))
        unrelated = self.obs('C', fragment(1, 'set-B'))
        self.assertEqual(self.report(a, duplicate, unrelated)['first_gap'], ())
        d = self.obs('D', fragment(1))
        self.assertEqual(self.report(a, duplicate, d)['recovery'], 'supported')
        self.assertEqual(self.report(a, duplicate, d)['survival'], 'unproven')
        self.assertEqual(self.report(a, duplicate, d, self.obs('C', fragment(2)))['survival'], 'supported')
        # One shared power dependency can disable two otherwise usable groups.
        self.assertEqual(self.report(a, self.obs('B', fragment(1)), unrelated,
                                     self.obs('D', fragment(0, 'set-B')))['first_gap'], ('power:Y',))

    def test_cache_never_repairs_a_durable_gap(self):
        cache = self.obs('A', role='cache')
        partial = self.obs('C', fragment(0), role='cache')
        r = self.report(cache, partial, self.obs('D', fragment(1)), losses=0)
        self.assertEqual(len(r['cache']), 2)
        self.assertEqual(len(r['durable']), 1)
        self.assertEqual((r['recovery'], r['survival']), ('unproven', 'unproven'))
        self.assertEqual(self.report(cache, self.obs('B'))['survival'], 'unproven')
        self.assertEqual(self.report(self.obs('B'), losses=0)['survival'], 'supported')

    def test_alternative_recovery_sets_against_exhaustive_losses(self):
        # Every minimal recovery set, written independently of the assessor:
        # A, B+C, B+D, C+D, or E+F. E and F belong to a different encoding.
        topology = self.topology + (binding('E', 'power:Z', 'rack:1'), binding('F', 'rack:2'))
        rows = (self.obs('A'), self.obs('B', fragment(0)), self.obs('C', fragment(1)),
                self.obs('D', fragment(2)), self.obs('E', fragment(0, 'set-B')),
                self.obs('F', fragment(1, 'set-B')))
        for mask in range(64):
            available = [b for i, b in enumerate(topology) if mask & (1 << i)]
            domains = sorted({d for b in available for d in b.domains})
            losses = [case for n in range(4) for case in combinations(domains, n)]

            def gap(case):
                live = {b.identity for b in available if not set(case).intersection(b.domains)}
                return not any(set(route) <= live for route in ('A', 'BC', 'BD', 'CD', 'EF'))

            expected = next((case for case in losses if gap(case)), None)
            observed = self.report(*(r for i, r in enumerate(rows) if mask & (1 << i)),
                                   bindings=topology, losses=3)
            self.assertEqual(observed['first_gap'], expected, mask)

    def test_freshness_incarnations_unknown_and_unavailable(self):
        for change in (dict(state='unknown'), dict(state='unavailable'), dict(expires=20),
                       dict(observed=21), dict(incarnation='old'), dict(role='cache', expires=20)):
            r = self.report(self.obs('A', **change))
            self.assertEqual((r['durable'], r['cache'], len(r['excluded'])), ((), (), 1))
            self.assertEqual(r['first_gap'], ())
        for topology in ((), (binding('A'),), (replace(self.topology[0], expires=20),)):
            self.assertEqual(self.report(self.obs('A'), bindings=topology)['recovery'], 'unproven')
        self.assertEqual(self.report(self.obs('A'), now=10)['recovery'], 'supported')
        self.assertEqual(self.report(self.obs('A'), now=30)['recovery'], 'unproven')

    def test_fail_closed_on_conflicts_and_bounds(self):
        a = self.obs('A', fragment(0))
        for row in (a, self.obs('A', evidence='other'), self.obs('B', evidence=a.evidence),
                    self.obs('B', fragment(1, k=1)), self.obs('B', fragment(3)),
                    self.obs('B', replace(fragment(0), digest='0' * 64)),
                    self.obs('B', replace(fragment(1), codec='other')),
                    self.obs('B', fragment(True)), self.obs('B', fragment(1, k=0)),
                    self.obs('B', role='backup?'), self.obs('B', state='planned')):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.report(a, row)
        for losses in (-1, True, 9):
            with self.assertRaises(ValueError):
                self.report(a, losses=losses)
        with self.assertRaisesRegex(ValueError, 'ambiguous binding'):
            self.report(a, bindings=self.topology + (binding('A', 'other'),))
        with self.assertRaisesRegex(ValueError, 'evidence bound'):
            self.report(*([a] * 129))
        many = tuple(binding(str(i), 'rack:' + str(i)) for i in range(24))
        with self.assertRaisesRegex(ValueError, 'scenario bound'):
            self.report(*(self.obs(b.identity) for b in many), bindings=many, losses=4)

    def test_historical_scope_and_local_only_integrity(self):
        with self.p.workspace(expected=self.point) as w:
            w.put('data', b'new')
        self.assertEqual(self.report(self.obs('A'))['recovery'], 'supported')
        with self.assertRaisesRegex(ValueError, 'revision mismatch'):
            identify(self.p, 'data', at=self.p.head, expected=self.rev)
        self.p.blocks = lambda key: self.fail('unexpected provider access')
        with self.assertRaisesRegex(ValueError, 'external block'):
            self.report()
        self.p.blocks = None
        self.p.volume = SimpleNamespace(provider=object())
        try:
            with self.assertRaisesRegex(ValueError, 'committed local package'):
                dependencies(self.p, [Pin(self.point, 'data', 'native', self.rev)])
            with self.assertRaisesRegex(ValueError, 'external block'):
                self.report()
        finally:
            self.p.volume = None
        self.p.db.execute("UPDATE blocks SET data=x'00' WHERE hash=?", (self.target.digest,))
        with self.assertRaisesRegex(ValueError, 'corrupt'):
            self.report(self.obs('A'))


if __name__ == '__main__':
    unittest.main()
