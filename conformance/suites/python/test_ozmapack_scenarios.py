# SPDX-License-Identifier: MIT
"""Synthetic named-loss evidence over committed in-memory OzmaPack blocks."""

from dataclasses import replace
import unittest

from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_protection import Binding, Fragment, Observation, assess, assess_scenarios, identify
from ozma_sdk.ozmapack_requirements import Request, Requirement, project
from test_ozmapack_layouts import MemoryPack


class Scenarios(unittest.TestCase):
    def setUp(self):
        self.pack = p = MemoryPack()
        self.addCleanup(p.close)
        with p.workspace(expected=p.head) as w:
            rev = w.put('table', b'x' * 4096 + b'y', rep='raw', layout='paged')
            other = w.put('copy', b'x' * 4096)
        self.pin = Pin(p.head, 'table', 'raw', rev)
        self.other = Pin(p.head, 'copy', 'native', other)
        with p.workspace(expected=p.head) as w:
            w.retire('copy')
        self.scope = dict(at=self.pin.generation, expected=rev, rep='raw', path=(0,))
        self.block = identify(p, 'table', **self.scope)
        self.requests = (
            Request(self.pin, Requirement('one', (('X', 'Y'), ('X',), ('Y', 'X')), (('ram', 'allow'),), ('EU',))),
            Request(self.other, Requirement('retained', (('X',), ('Z',)), (('ram', 'deny'),), ('AU',))),
            Request(self.pin, Requirement('two', (('Y', 'X'), ('X', 'missing')), ())),
            Request(self.pin, None), Request(replace(self.pin, generation=p.head), None),
        )
        self.bindings = tuple(Binding(i, 'v1', (i, 'site:' + i), 'top:' + i, 'fixture', 1, 10)
                              for i in ('X', 'Y', 'Z'))
        self.rows = tuple(Observation(self.block, i, 'v1', 'slot', 'durable', 'verified',
                                      'obs:' + i, 'fixture', 1, 10, None) for i in ('X', 'Y'))
        self.kw = dict(index=0, scopes=('ram',), path=(0,), bindings=self.bindings,
                       observations=self.rows, now=5, losses=1)
        p.db.execute('PRAGMA query_only=ON')

    def run_view(self, requests=None, **changes):
        return assess_scenarios(self.pack, self.pack.id, self.requests if requests is None else requests,
                                **dict(self.kw, **changes))

    def test_exact_scope_shared_declarations_and_count_independence(self):
        view = self.run_view()
        self.assertEqual(view['authority'], 'none')
        self.assertEqual(view['selected'], (0, 2, 3))
        self.assertEqual(view['other_references'], (1, 4))
        self.assertEqual(view['declarations']['survival_unspecified'], [3])
        self.assertEqual(view['shared_declarations']['survival_unspecified'], [3, 4])
        shared = project(self.pack, self.pack.id, self.requests, scopes=('ram',))['blocks'][self.block.digest]
        for field, value in view['shared_declarations'].items():
            self.assertEqual(shared[field], value)
        self.assertTrue(shared['cache']['ram']['disagreement'])
        self.assertTrue(shared['incompatible_durable_restrictions'])
        count = assess(self.pack, 'table', **self.scope, bindings=self.bindings,
                       observations=self.rows, now=5, losses=1)
        self.assertEqual(view['count_assessment'], count)
        self.assertEqual(count['survival'], 'supported')
        single, pair, unknown = view['named']
        self.assertEqual(single['requested_by'], [0])
        self.assertEqual(single['survival'], 'supported')
        self.assertEqual(pair['simultaneous_losses'], ('X', 'Y'))
        self.assertEqual([view['requests'][i].requirement.source for i in pair['requested_by']], ['one', 'two'])
        self.assertEqual(pair['survival'], 'unproven')
        self.assertEqual(unknown['unknown_domains'], ('missing',))
        self.assertEqual(unknown['survival'], 'unproven')
        self.assertEqual(self.run_view(losses=0)['named'], view['named'])

    def test_same_cardinality_different_outcomes_and_coding_groups(self):
        # X: whole, Y and Z: distinct indices. Y and Z share power.
        bindings = (self.bindings[0], *[replace(b, domains=(b.identity, 'power')) for b in self.bindings[1:]])
        rows = (self.rows[0], *[replace(self.rows[1], binding=name, evidence='part:' + name,
                                       fragment=Fragment('g', 'synthetic/v1', 2, 3, i, str(i) * 64))
                                for i, name in enumerate(('Y', 'Z'))])
        requests = (Request(self.pin, Requirement('test', (('Y', 'Z'), ('X', 'power'), ('X',)), ())),)
        result = self.run_view(requests, bindings=bindings, observations=rows, losses=2)
        self.assertEqual(result['count_assessment']['survival'], 'unproven')
        self.assertEqual({c['simultaneous_losses']: c['survival'] for c in result['named']},
                         {('X',): 'supported', ('X', 'power'): 'unproven', ('Y', 'Z'): 'supported'})
        for change in (dict(role='cache'), dict(expires=5), dict(fragment=replace(rows[2].fragment, group='g2'))):
            changed = (*rows[:2], replace(rows[2], **change))
            row = self.run_view(requests, bindings=bindings, observations=changed)['named'][0]
            self.assertEqual(row['survival'], 'unproven')

    def test_shared_bus_defeats_depth_despite_all_named_pairs_surviving(self):
        pairs = (('X', 'Y'), ('X', 'Z'), ('Y', 'Z'))
        requests = (Request(self.pin, Requirement('archive', pairs, ())),)
        rows = (*self.rows, replace(self.rows[0], binding='Z', evidence='obs:Z'))
        disjoint = self.run_view(requests, observations=rows, losses=2)
        shared = tuple(replace(b, domains=(*b.domains, 'bus')) if b.identity in ('X', 'Y') else b
                       for b in self.bindings)
        correlated = self.run_view(requests, bindings=shared, observations=rows, losses=2)
        for result in (disjoint, correlated):
            self.assertEqual(result['authority'], 'none')
            self.assertEqual({c['simultaneous_losses']: c['survival'] for c in result['named']},
                             {pair: 'supported' for pair in pairs})
        self.assertEqual(disjoint['count_assessment']['survival'], 'supported')
        self.assertEqual(correlated['count_assessment']['survival'], 'unproven')
        explicit = (Request(self.pin, Requirement('archive', (('bus', 'Z'),), ())),)
        failed, = self.run_view(explicit, bindings=shared, observations=rows, losses=2)['named']
        self.assertEqual(failed['unknown_domains'], ())
        self.assertEqual(failed['survival'], 'unproven')

    def test_unknowns_are_not_successes(self):
        for change in (dict(role='cache'), dict(state='unknown'), dict(expires=5), dict(incarnation='old')):
            rows = (replace(self.rows[0], **change), self.rows[1])
            view = self.run_view(observations=rows)
            self.assertEqual(view['named'][0]['unknown_domains'], ('X',))
            self.assertEqual(view['named'][0]['survival'], 'unproven')
        blank = self.run_view((Request(self.pin, None), Request(self.pin, Requirement('empty', (), ()))))
        self.assertEqual(blank['named'], ())
        self.assertEqual(blank['declarations']['survival_unspecified'], [0, 1])
        self.assertTrue(all(c['survival'] == 'unproven' for c in self.run_view(observations=())['named']))

    def test_other_pin_same_digest_and_wrong_path_rejected(self):
        for index, path in ((1, ()), (4, (0,)), (0, (1,)), (0, ())):
            with self.assertRaisesRegex(ValueError, 'wrong block or point'):
                self.run_view(index=index, path=path)
        view = self.run_view(index=1, path=(), observations=())
        self.assertEqual(view['selected'], (1,))
        self.assertEqual(view['count_assessment']['block'].digest, self.block.digest)
        self.assertEqual(view['count_assessment']['recovery'], 'unproven')

    def test_reuse_validation_and_bounds(self):
        for changes in (dict(index=True), dict(index=-1), dict(index=5), dict(losses=9),
                        dict(observations=self.rows * 2), dict(scopes=()), dict(path=(2,))):
            with self.assertRaises(ValueError):
                self.run_view(**changes)
        with self.assertRaisesRegex(ValueError, 'wrong package'):
            assess_scenarios(self.pack, 'wrong', self.requests, **self.kw)
        for requests in ((self.requests[0],) * 2, (self.requests[3],) * 129,
                         (Request(replace(self.pin, revision='0' * 64), None),),
                         (Request(self.pin, Requirement('dup', (('X', 'X'),), ())),)):
            with self.assertRaises(ValueError):
                self.run_view(requests)
        clauses = tuple((str(i),) for i in range(16))
        view = self.run_view(tuple(Request(self.pin, Requirement(str(i), clauses, ())) for i in range(128)))
        self.assertEqual(len(view['named']), 16)
        self.assertEqual(view['named'][0]['requested_by'], list(range(128)))
