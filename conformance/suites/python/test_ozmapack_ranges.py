# SPDX-License-Identifier: MIT
"""Stored byte ranges against synthetic v1 reads, including repeated subtrees."""

from copy import deepcopy
from dataclasses import replace
import random
import unittest
from unittest.mock import patch

from ozma_sdk.ozmapack import CHUNK, PAGE
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from ozma_sdk.ozmapack_protection import Block, Binding, Observation, assess_resource
from ozma_sdk.ozmapack_ranges import assess_ranges
from ozma_sdk.ozmapack_requirements import Request, Requirement
from test_ozmapack_layouts import MemoryPack


class Ranges(unittest.TestCase):
    def setUp(self):
        self.pack = p = MemoryPack()
        self.addCleanup(p.close)
        with p.workspace(expected=p.head) as w:
            rev = w.put('item', b'prefix', layout='paged', rep='raw')
        with p.workspace(expected=p.head) as w:
            rev = w.sparse_write('item', 3 * CHUNK, b'tail', expected=rev, layout='paged', rep='raw')
        self.data = b'prefix' + bytes(3 * CHUNK - 6) + b'tail'
        self.pin = pin = Pin(p.head, 'item', 'raw', rev)
        self.inv = inv = dependencies(p, (pin,))
        self.root = inv.roots[0]
        self.first, self.shared, again, self.last = inv.blocks[self.root].children
        self.assertEqual(self.shared, again)
        self.zero = inv.blocks[self.shared].children[0]
        self.bindings = tuple(Binding(i, 'v', (i,), 'top:' + i, 'fixture', 1, 20) for i in 'XY')
        self.obs = tuple(Observation(Block(pin.generation, rev, key, d.logical_bytes, d.height),
                                     site, 'v', key, 'durable', 'verified', site + key, 'fixture', 1, 20, None)
                         for key, d in inv.blocks.items() for site in 'XY')
        self.request = Request(pin, Requirement('owner', (('X',), ('unknown',)), ()))
        self.body = p.resolve('item', 'raw', at=pin.generation)
        self.ranges = ((0, 6), (CHUNK, 1), (2 * CHUNK, 1), (3 * CHUNK, 4),
                       (CHUNK - 1, 2), (3 * CHUNK - 1, 2), (0, len(self.data)))

    def report(self, missing=(), **kwargs):
        opts = dict(bindings=self.bindings, observations=tuple(o for o in self.obs if o.block.digest not in missing),
                    now=10, losses=1, scopes=('ram',))
        return assess_resource(self.pack, self.pack.id, self.request, **dict(opts, **kwargs))

    def test_relayout_round_trip_does_not_transfer_range_evidence(self):
        old = self.report((self.shared,))
        pin = self.pin
        pins = [pin]
        for layout in ('stream', 'paged'):
            with self.pack.workspace(expected=self.pack.head) as w:
                rev = w.relayout('item', rep='raw', expected=pin.revision,
                                 layout=layout, max_bytes=len(self.data))
            pin = replace(pin, generation=self.pack.head, revision=rev)
            pins.append(pin)
        self.assertEqual(pin.revision, self.pin.revision)
        self.assertNotEqual(pin.generation, self.pin.generation)
        span = (CHUNK - 1, 2)
        for pin in pins:
            inv = dependencies(self.pack, (pin,))
            if pin != self.pin:
                with self.assertRaisesRegex(ValueError, 'mismatched resource scope'):
                    assess_ranges(inv, old, (span,), now=10)
            report = assess_resource(self.pack, self.pack.id, Request(pin, None), scopes=('ram',),
                                     bindings=(), observations=(), now=10, losses=0)
            row = assess_ranges(inv, report, (span,), now=10)['ranges'][0]
            item = self.pack.resolve('item', 'raw', at=pin.generation)
            with patch.object(self.pack, 'block', wraps=self.pack.block) as reads:
                self.assertEqual(item.read(*span), self.data[CHUNK - 1:CHUNK + 1])
            self.assertEqual(set(row['dependencies']), {call.args[0] for call in reads.call_args_list})
            self.assertEqual(row['recovery_gaps'], row['dependencies'])
        historical = assess_ranges(self.inv, old, (span,), now=10)['ranges'][0]
        self.assertEqual(historical['recovery_gaps'], (self.shared,))

    def test_shared_branch_with_live_prefix_and_tail(self):
        report = self.report((self.shared,))
        result = assess_ranges(self.inv, report, self.ranges, now=10)
        self.assertEqual(result['authority'], 'none')
        self.assertIn('excludes catalog and bootstrap', result['coverage'])
        self.assertEqual(result['gap_details'][self.shared]['evidence'], 'missing')
        self.assertEqual([r['recovery'] for r in result['ranges']],
                         ['supported', 'unproven', 'unproven', 'supported', 'unproven', 'unproven', 'unproven'])
        self.assertEqual(result['ranges'][-1]['recovery_gaps'], (self.shared,))
        self.assertEqual(set(result['ranges'][-1]['dependencies']), set(self.inv.blocks))
        # Remove only the branch from the synthetic catalog after inventory.
        self.pack.db.execute('DELETE FROM blocks WHERE hash=?', (self.shared,))
        for row in result['ranges']:
            a, n = row['offset'], row['length']
            if row['recovery_gaps']:
                with self.assertRaisesRegex(ValueError, 'missing shared block'):
                    self.body.read(a, n)
            else:
                self.assertEqual(self.body.read(a, n), self.data[a:a+n])

    def test_each_loss_against_real_reads_and_exact_paths(self):
        rng = random.Random(72)
        ranges = self.ranges + tuple((i, rng.randint(1, len(self.data)-i))
                                     for i in rng.sample(range(len(self.data)), 25))
        fetch = self.pack.block
        for digest in self.inv.blocks:
            view = assess_ranges(self.inv, self.report((digest,)), ranges, now=10)
            def surviving(key):
                if key == digest:
                    raise KeyError(key)
                return fetch(key)
            for row in view['ranges']:
                a, n = row['offset'], row['length']
                with patch.object(self.pack, 'block', wraps=fetch) as reads:
                    self.assertEqual(self.body.read(a, n), self.data[a:a+n])
                    self.assertEqual({c.args[0] for c in reads.call_args_list}, set(row['dependencies']))
                with patch.object(self.pack, 'block', side_effect=surviving):
                    if row['recovery'] == 'supported':
                        self.assertEqual(self.body.read(a, n), self.data[a:a+n])
                    else:
                        with self.assertRaisesRegex(ValueError, 'missing shared block'):
                            self.body.read(a, n)

    def test_partial_repeated_branch_not_deduplicated_too_early(self):
        with self.pack.workspace(expected=self.pack.head) as w:
            data = (b'a' * PAGE + b'b' * (CHUNK - PAGE)) * 2
            rev = w.put('repeat', data, layout='paged')
        pin = Pin(self.pack.head, 'repeat', 'native', rev)
        inv = dependencies(self.pack, (pin,))
        report = assess_resource(self.pack, self.pack.id, Request(pin, None), scopes=('ram',),
                                 bindings=(), observations=(), now=10, losses=0)
        row = assess_ranges(inv, report, ((CHUNK - 1, 2),), now=10)['ranges'][0]
        self.assertEqual(len(row['dependencies']), 4)
        self.assertEqual(set(row['recovery_gaps']), set(inv.blocks))
        self.assertEqual(row['named'], ())

    def test_distinct_uncertainties(self):
        rows = tuple(replace(o, expires=10) if o.block.digest == self.zero else o
                     for o in self.obs if o.block.digest != self.last
                     and not (o.block.digest == self.shared and o.binding == 'Y'))
        report = self.report(observations=rows, unsupported=(self.last,))
        view = assess_ranges(self.inv, report, self.ranges, now=10)
        mid = view['ranges'][1]
        self.assertEqual(mid['recovery_gaps'], (self.zero,))
        self.assertEqual(set(mid['count_gaps']), {self.shared, self.zero})
        self.assertEqual(set(mid['named'][0]['gaps']), {self.shared, self.zero})
        self.assertEqual(view['gap_details'][self.last]['evidence'], 'unsupported')
        self.assertEqual(view['gap_details'][self.zero]['count_assessment']['excluded'][0][1],
                         'outside validity interval')
        self.assertEqual(view['gap_details'][self.root]['named'][1]['unknown_domains'], ('unknown',))
        self.assertEqual(view['ranges'][0]['recovery'], 'supported')
        self.assertEqual(view['ranges'][0]['named'][1]['survival'], 'unproven')

    def test_terabyte_sparse_without_expanding_slots(self):
        n = 1 << 40
        with self.pack.workspace(expected=self.pack.head) as w:
            rev = w.put('big', b'')
        with self.pack.workspace(expected=self.pack.head) as w:
            rev = w.truncate('big', n, layout='paged', expected=rev)
        pin = Pin(self.pack.head, 'big', 'native', rev)
        inv = dependencies(self.pack, (pin,))
        report = assess_resource(self.pack, self.pack.id, Request(pin, None), scopes=('ram',),
                                 bindings=(), observations=(), now=10, losses=0)
        with patch.object(self.pack, 'block', side_effect=AssertionError('reread')):
            view = assess_ranges(inv, report, ((0, n), (1, n-2), (n-1, 1)), now=10)
        self.assertEqual([len(r['dependencies']) for r in view['ranges']], [6, 6, 6])

    def test_aggregate_limit(self):
        data = b''.join(i.to_bytes(4, 'little') * (PAGE // 4) for i in range(512))
        with self.pack.workspace(expected=self.pack.head) as w:
            rev = w.put('dense', data, layout='paged')
        pin = Pin(self.pack.head, 'dense', 'native', rev)
        inv = dependencies(self.pack, (pin,))
        report = assess_resource(self.pack, self.pack.id, Request(pin, None), scopes=('ram',),
                                 bindings=(), observations=(), now=10, losses=0)
        with self.assertRaisesRegex(ValueError, 'range membership limit'):
            assess_ranges(inv, report, ((0, len(data)),)*128, now=10)

    def test_reject_stale_inconsistent_and_invalid(self):
        report = self.report()
        for now in (9, 11, True):
            with self.assertRaises(ValueError):
                assess_ranges(self.inv, report, self.ranges, now=now)
        for bad in ((), ((0, 0),), ((-1, 1),), ((0, True),), ((len(self.data), 1),),
                    ((0, len(self.data)+1),), ((0, 1),)*129):
            with self.assertRaises(ValueError):
                assess_ranges(self.inv, report, bad, now=10)
        changed = deepcopy(self.inv)
        root = changed.blocks[self.root]
        changed.blocks[self.root] = replace(root, children=root.children[::-1])
        for inv in (changed, replace(self.inv, package_id='other'), replace(self.inv, roots=(self.zero,)),
                    replace(self.inv, pins=(replace(self.pin, representation='other'),))):
            with self.assertRaises(ValueError):
                assess_ranges(inv, report, self.ranges, now=10)
        bad = deepcopy(report)
        bad['blocks'][self.last]['count_assessment']['as_of'] = 9
        stale = deepcopy(report)
        counts = stale['blocks'][self.root]['count_assessment']
        counts['durable'] = tuple((o, replace(b, expires=10)) for o, b in counts['durable'])
        for row in (bad, stale, dict(report, authority='write'), dict(report, recovery_gaps=(self.first,)),
                    dict(report, blocks={}), dict(report, named=())):
            with self.assertRaises(ValueError):
                assess_ranges(self.inv, row, self.ranges, now=10)
