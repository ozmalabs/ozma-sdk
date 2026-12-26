# SPDX-License-Identifier: MIT
"""Synthetic evidence for a real, repeated, three-level v1 tree."""

from dataclasses import replace
import unittest
from unittest.mock import patch

from ozma_sdk.ozmapack import CHUNK
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_protection import (
    Binding, Fragment, Observation, assess_resource, assess_scenarios, identify,
)
from ozma_sdk.ozmapack_requirements import Request, Requirement
from test_ozmapack_layouts import MemoryPack


class ResourceReport(unittest.TestCase):
    def setUp(self):
        self.p = p = MemoryPack()
        self.addCleanup(p.close)
        with p.workspace(expected=p.head) as w:
            rev = w.put('item', b'x' * (2 * CHUNK) + b'y', rep='raw', layout='paged')
            w.put('empty', b'')
        self.pin = Pin(p.head, 'item', 'raw', rev)
        self.request = Request(self.pin, Requirement('owner', (('X',), ('Y', 'X')), ()))
        with p.workspace(expected=p.head) as w:
            w.retire('item', rep='raw')
        p.db.execute('PRAGMA query_only=ON')
        self.paths = ((), (0,), (0, 0), (2,), (2, 0))
        self.targets = tuple(identify(p, 'item', at=self.pin.generation, expected=rev, rep='raw', path=path)
                             for path in self.paths)
        self.bindings = tuple(Binding(i, 'v', (i,), 'top:' + i, 'fixture', 1, 10) for i in 'XYZ')
        self.rows = tuple(self.obs(t, i) for t in self.targets for i in 'XY')

    def obs(self, target, name):
        return Observation(target, name, 'v', target.digest, 'durable', 'verified',
                           name + target.digest, 'fixture', 1, 10, None)

    def report(self, **kwargs):
        args = dict(request=self.request, bindings=self.bindings, observations=self.rows,
                    scopes=('ram',), losses=1, now=5)
        return assess_resource(self.p, self.p.id, **dict(args, **kwargs))

    def test_once_per_distinct_digest_and_single_block_parity(self):
        with patch.object(self.p, '_block', wraps=self.p._block) as loads:
            report = self.report()
        self.assertCountEqual([c.args[0] for c in loads.call_args_list], [t.digest for t in self.targets])
        self.assertEqual(len(report['blocks']), 5)
        self.assertEqual(report['root'], self.targets[0].digest)
        self.assertIn('excludes catalog and bootstrap', report['coverage'])
        self.assertEqual(report['authority'], 'none')
        self.assertEqual(report['recovery'], 'supported')
        self.assertEqual(report['count_survival'], 'supported')
        self.assertEqual([c['survival'] for c in report['named']], ['supported', 'unproven'])
        self.assertCountEqual(report['named'][1]['gaps'], report['blocks'])
        for path, target in zip(self.paths, self.targets):
            single = assess_scenarios(self.p, self.p.id, (self.request,), index=0, scopes=('ram',),
                                      path=path, now=5, losses=1, bindings=self.bindings,
                                      observations=tuple(o for o in self.rows if o.block == target))
            row = report['blocks'][target.digest]
            for key in ('count_assessment', 'named'):
                self.assertEqual(row[key], single[key])

    def test_leaves_alone_and_each_missing_block(self):
        report = self.report(observations=tuple(o for o in self.rows if not o.block.height))
        branches = {t.digest for t in self.targets if t.height}
        self.assertEqual(len(branches), 3)
        self.assertEqual(set(report['recovery_gaps']), branches)
        self.assertEqual(set(report['named'][0]['gaps']), branches)
        for target in self.targets:
            rest = tuple(o for o in self.rows if o.block != target)
            for skipped, status in [((), 'missing'), ((target.digest,), 'unsupported')]:
                report = self.report(observations=rest, unsupported=skipped)
                self.assertEqual(report['blocks'][target.digest]['evidence'], status)
                self.assertEqual(report['recovery'], 'unproven')
                self.assertEqual(report['count_survival'], 'unproven')
                self.assertEqual(report['count_gaps'], (target.digest,))
                self.assertEqual(report['named'][0]['gaps'], (target.digest,))

    def test_shared_branch_loss_matches_failed_ranges(self):
        # The two copies of the repeated branch share X. Other blocks retain Y.
        branch = self.targets[1]
        rows = tuple(replace(o, binding='Z', evidence='Z' + branch.digest)
                     if o.block == branch and o.binding == 'Y' else o for o in self.rows)
        bindings = (*self.bindings[:2], replace(self.bindings[2], domains=('X', 'Z')))
        report = self.report(bindings=bindings, observations=rows)
        self.assertEqual(report['recovery'], 'supported')
        self.assertEqual(report['count_gaps'], (branch.digest,))
        self.assertEqual(report['named'][0]['gaps'], (branch.digest,))
        item = self.p.resolve('item', 'raw', at=self.pin.generation)
        fetch = self.p.block

        def surviving_blocks(key):
            if key == branch.digest:
                raise KeyError(key)
            return fetch(key)

        with patch.object(self.p, 'block', side_effect=surviving_blocks):
            for leaf in (t for t in self.targets if not t.height):
                self.assertEqual(len(self.p.block(leaf.digest)), leaf.logical_size)
            for start in (0, CHUNK):
                with self.assertRaisesRegex(ValueError, 'missing shared block'):
                    item.read(start, 1)
            self.assertEqual(item.read(2 * CHUNK, 1), b'y')

    def test_stale_cache_only_and_partial_routes(self):
        digest = self.targets[1].digest
        rows = list(self.rows)
        rows[2] = replace(rows[2], role='cache')
        rows[3] = replace(rows[3], expires=5)
        report = self.report(observations=tuple(rows))
        row = report['blocks'][digest]
        counts = row['count_assessment']
        self.assertEqual(row['evidence'], 'no eligible durable evidence')
        self.assertEqual(counts['excluded'][0], (rows[3], 'outside validity interval'))
        self.assertEqual(counts['cache'][0][0], rows[2])
        self.assertEqual(row['named'][0]['unknown_domains'], ('X',))
        self.assertEqual(report['recovery_gaps'], (digest,))
        rows[2] = self.rows[2]
        report = self.report(observations=tuple(rows))
        self.assertEqual(report['recovery'], 'supported')
        self.assertEqual(report['count_gaps'], (digest,))
        self.assertEqual(report['named'][0]['gaps'], (digest,))

    def test_mixed_coding_and_duplicate_index(self):
        target = self.targets[0]
        def part(name, index):
            return replace(self.obs(target, name), fragment=Fragment('root', 'test/v1', 2, 3, index, str(index)*64))
        rows = (self.rows[0], part('Y', 0), part('Z', 1), *self.rows[2:])
        self.assertEqual(self.report(observations=rows)['count_survival'], 'supported')
        rows = (self.rows[0], part('Y', 0), part('Z', 0), *self.rows[2:])
        self.assertEqual(self.report(observations=rows)['count_gaps'], (target.digest,))

    def test_empty_leaf_and_unspecified_requirements(self):
        r = self.p.resolve('empty')
        pin = Pin(self.p.head, 'empty', 'native', r.revision)
        report = self.report(request=Request(pin, None), observations=(), losses=0)
        self.assertEqual(tuple(report['blocks']), (r.root,))
        self.assertEqual(report['recovery'], 'unproven')
        self.assertEqual(report['named'], ())
        self.assertEqual(report['declarations']['survival_unspecified'], [0])

    def test_foreign_or_ambiguous_inputs(self):
        a, b = self.rows[0], self.rows[2]
        for invalid in (replace(b, evidence=a.evidence), replace(b, slot=a.slot),
                        replace(b, block=replace(b.block, point=self.p.head)),
                        replace(b, block=replace(b.block, height=0)),
                        replace(b, block=replace(b.block, digest='0' * 64))):
            with self.assertRaises(ValueError):
                self.report(observations=(a, invalid))
        for ids in ((a.block.digest,), ('0' * 64,), (a.block.digest,) * 2):
            with self.assertRaises(ValueError):
                self.report(unsupported=ids)
        part = Fragment('g', 'test/v1', 1, 2, 0, 'f' * 64)
        with self.assertRaisesRegex(ValueError, 'conflicting coding group'):
            self.report(observations=(replace(a, fragment=part), replace(b, fragment=part)))

    def test_aggregate_and_per_block_work_limits(self):
        with self.assertRaisesRegex(ValueError, 'evidence bound'):
            self.report(observations=self.rows[:1] * 8193)
        bindings = tuple(Binding(str(i), 'v', (str(i % 12),), f'top:{i}', 'fixture', 1, 10)
                         for i in range(128))
        rows = tuple(self.obs(t, b.identity) for t in self.targets for b in bindings)
        with self.assertRaisesRegex(ValueError, 'block evidence bound'):
            self.report(bindings=bindings, observations=(*rows[:128], rows[0]))
        with self.assertRaisesRegex(ValueError, 'resource scenario work bound'):
            self.report(bindings=bindings, observations=rows, losses=6)
