# SPDX-License-Identifier: MIT
"""Synthetic exact-slot observations, no providers or changes to storage."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_protection import (
    Binding, Fragment, Observation, assess_destination, assess_scenarios, identify,
)
from ozma_sdk.ozmapack_requirements import Request, Requirement
from test_ozmapack_layouts import MemoryPack


class Destination(unittest.TestCase):
    def setUp(self):
        self.p = p = MemoryPack()
        self.addCleanup(p.close)
        with p.workspace(expected=p.head) as w:
            rev = w.put('table', b'a' * 4096 + b'b', rep='raw', layout='paged')
            w.put('shared', b'a' * 4096)
        self.pin = Pin(p.head, 'table', 'raw', rev)
        self.request = Request(self.pin, Requirement('owner', (('X',), ('X', 'Y'), ('W',)), ()))
        self.block = identify(p, 'table', at=p.head, expected=rev, rep='raw', path=(0,))
        with p.workspace(expected=p.head) as w:
            w.retire('table', rep='raw')
        p.db.execute('PRAGMA query_only=ON')
        self.bindings = tuple(Binding(k, 'v2', (k,), 'top:' + k, 'fixture', 1, 10) for k in 'WXYZ')
        self.destinations = tuple((k, 'v2', 'new') for k in 'XYZ')
        self.old = (self.obs('W', 'old'), self.obs('X', 'old'))
        self.parts = tuple(self.obs(k, 'new', Fragment('g', 'fixture/v1', 2, 3, i, str(i)*64))
                           for i, k in enumerate('XYZ'))

    def obs(self, binding, slot, fragment=None):
        return Observation(self.block, binding, 'v2', slot, 'durable', 'verified',
                           binding + ':' + slot, 'fixture', 1, 10, fragment)

    def view(self, rows, **changes):
        opts = dict(request=self.request, scopes=('ram',), path=(0,), destinations=self.destinations,
                    observations=rows, bindings=self.bindings, now=5, losses=1)
        return assess_destination(self.p, self.p.id, **dict(opts, **changes))

    def test_source_masks_interrupted_staging_and_parity_with_existing_assessor(self):
        for n in range(4):
            rows = self.old + self.parts[:n]
            with patch.object(self.p, 'block', wraps=self.p.block) as loads:
                result = self.view(rows)
            self.assertEqual(loads.call_count, 2)  # one root-to-leaf lookup
            self.assertEqual(result['authority'], 'none')
            self.assertEqual(result['missing'], self.destinations[n:])
            self.assertEqual(result['observation_indexes'], tuple(range(2, 2 + n)))
            self.assertEqual(result['combined']['count_assessment']['survival'], 'supported')
            dest = result['destination']['count_assessment']
            self.assertEqual(dest['recovery'], 'supported' if n >= 2 else 'unproven')
            self.assertEqual(dest['survival'], 'supported' if n == 3 else 'unproven')
            for label, subset in [('combined', rows), ('destination', self.parts[:n])]:
                direct = assess_scenarios(self.p, self.p.id, (self.request,), scopes=('ram',),
                                          index=0, path=(0,), observations=subset,
                                          bindings=self.bindings, now=5, losses=1)
                for field in ('count_assessment', 'named'):
                    self.assertEqual(result[label][field], direct[field])
        clauses = {c['simultaneous_losses']: c for c in result['destination']['named']}
        self.assertEqual(clauses[('X',)]['survival'], 'supported')
        self.assertEqual(clauses[('X','Y')]['survival'], 'unproven')
        self.assertEqual(clauses[('W',)]['unknown_domains'], ('W',))
        self.assertEqual(clauses[('W',)]['requested_by'], [0])
        self.assertEqual(result['request'].requirement.source, 'owner')

    def test_root_replicas_and_overlapping_domains(self):
        root = identify(self.p, 'table', at=self.pin.generation, expected=self.pin.revision, rep='raw')
        rows = tuple(replace(self.obs(k,'new'), block=root) for k in 'XY')
        result = self.view(rows, path=())
        self.assertEqual(result['missing'], (self.destinations[2],))
        self.assertEqual(result['destination']['count_assessment']['survival'], 'supported')
        bindings = tuple(replace(b, domains=(*b.domains,'shared')) for b in self.bindings)
        result = self.view(rows, path=(), bindings=bindings)
        counts = result['destination']['count_assessment']
        self.assertEqual(counts['first_gap'], ('shared',))
        self.assertEqual(counts['survival'], 'unproven')
        self.assertEqual(counts['block'], root)

    def test_identity_includes_incarnation_and_slot(self):
        old = replace(self.parts[0], incarnation='v1', evidence='old-X')
        result = self.view((old, *self.old, self.parts[1]))
        self.assertEqual(result['missing'], (self.destinations[0], self.destinations[2]))
        self.assertEqual(result['observation_indexes'], (3,))
        self.assertEqual(result['destination']['count_assessment']['excluded'], ())
        stale = self.view((old,), destinations=(('X', 'v1', 'new'),))
        self.assertEqual(stale['missing'], ())
        self.assertEqual(stale['destination']['count_assessment']['excluded'],
                         ((old, 'missing, stale or replaced binding'),))
        self.assertEqual(stale['observations'][0], old)
        self.assertEqual(stale['bindings'], self.bindings)

    def test_excluded_and_cache_are_present_but_never_durable(self):
        for changes, reason in [({'expires': 5}, 'outside validity interval'),
                                ({'state': 'unknown'}, 'unknown'), ({'state': 'unavailable'}, 'unavailable')]:
            row = replace(self.parts[0], **changes)
            view = self.view((*self.old, row, self.parts[1]))
            self.assertEqual(view['missing'], (self.destinations[2],))
            counts = view['destination']['count_assessment']
            self.assertEqual(counts['excluded'], ((row, reason),))
            self.assertEqual(counts['recovery'], 'unproven')
        cache = replace(self.obs('X','new'), role='cache')
        view = self.view((*self.old,cache,self.parts[1]), losses=0)
        counts = view['destination']['count_assessment']
        self.assertEqual(counts['cache'][0][0], cache)
        self.assertEqual(counts['survival'], 'unproven')
        for topology in (self.bindings[2:], tuple(replace(b, domains=None) for b in self.bindings),
                         tuple(replace(b, expires=5) for b in self.bindings)):
            counts = self.view(self.parts[:2], bindings=topology)['destination']['count_assessment']
            self.assertTrue(counts['excluded'])
            self.assertEqual(counts['recovery'], 'unproven')

    def test_unselected_fragments_cannot_complete_selected_group(self):
        rows = (replace(self.parts[0],slot='old'), self.parts[1])
        result = self.view(rows, request=Request(self.pin, None))
        self.assertEqual(result['combined']['count_assessment']['recovery'], 'supported')
        self.assertEqual(result['destination']['count_assessment']['recovery'], 'unproven')
        self.assertEqual(result['destination']['named'], ())
        self.assertEqual(result['declarations']['survival_unspecified'], [0])

    def test_reject_conflicts_even_outside_selection(self):
        other = identify(self.p, 'shared', at=self.pin.generation,
                         expected=self.p.resolve('shared').revision)
        self.assertEqual(other.digest, self.block.digest)
        for rows in ((self.old[0], self.old[0]), (replace(self.old[0], block=other),),
                     (self.parts[0], replace(self.old[0], fragment=replace(self.parts[0].fragment, k=1)))):
            with self.assertRaises(ValueError):
                self.view(rows)
        for bad in ((), self.destinations * 2, self.destinations * 43, ['X'], ('X',),
                    (('X','v2'),), (('X','v2',''),), (('X',True,'new'),)):
            with self.assertRaises(ValueError):
                self.view(self.old, destinations=bad)
        for changes in (dict(path=(1,)), dict(losses=True), dict(scopes=()),
                        dict(request=Request(replace(self.pin, revision='0'*64), None))):
            with self.assertRaises(ValueError):
                self.view(self.old, **changes)
