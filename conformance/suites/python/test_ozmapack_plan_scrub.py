# SPDX-License-Identifier: MIT
"""Synthetic independent originals and target observations, no devices."""

import unittest
from collections import Counter
from dataclasses import replace
from unittest.mock import patch

from ozma_sdk.ozmapack import PAGE, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_plan_scrub import scrub_plans
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup
from test_ozmapack_layouts import MemoryPack


class Scrub(unittest.TestCase):
    def setUp(self):
        p = self.p = MemoryPack('fixture')
        self.addCleanup(p.close)
        page, tail = b'a' * PAGE, b'odd'
        a, b, c = self.keys = tuple(map(_leaf, (page, tail, b'new')))
        self.originals = {a: page, b: tail, c: b'new'}
        with p.workspace(expected=p.head) as w:
            rev = w.put('db', page + tail, layout='paged')
            root = w.put('page', page, layout='stream')
            group = w.put('group', tail, layout='grouped')
            w.put('omitted', b'unselected')
        first = p.head
        with p.workspace(expected=p.head) as w:
            changed = w.patch('db', PAGE, b'new', expected=rev)
        second = p.head
        with p.workspace(expected=p.head) as w:
            w.retire('db')
        self.pins = [Pin(first, 'db', 'native', rev), Pin(second, 'db', 'native', changed),
                     Pin(p.head, 'page', 'native', root), Pin(first, 'group', 'native', group)]
        self.pins.append(self.pins[0])
        self.entries = [(b, LeafPlan(3, groups=(XorGroup('g', ('d0', 'd1', 'parity')),))),
                        (a, LeafPlan(PAGE, ('sole',))), (c, LeafPlan(3, ('new1', 'new2')))]
        self.entries.append(self.entries[0])
        self.store = {}
        for key, plan in self.entries[:3]:
            for loc, buf in prepare_leaf(key, self.originals[key], plan=plan).items():
                self.store[loc] = PieceReadback(key, loc, 'stage-' + loc, buf)
        self.stages = {loc: item.stage for loc, item in self.store.items()}
        self.calls = []
        p.verify(expected=p.head)
        p.db.execute('PRAGMA query_only=ON')

    def original(self, key, size):
        self.calls.append(('source', key, size))
        if key not in self.originals:
            raise Unavailable()
        return self.originals[key]

    def target(self, loc, size):
        self.calls.append(('target', loc, size))
        if loc not in self.store:
            raise Unavailable()
        return self.store[loc]

    def scrub(self, **changes):
        self.calls.clear()
        opts = dict(expected_package='fixture', pins=self.pins, entries=self.entries, scope='test',
                    stages=self.stages, authorize=lambda _: True, original=self.original,
                    authorize_target=lambda *_: True, readback=self.target, max_reads=9, max_bytes=8210)
        opts.update(changes)
        result = scrub_plans(self.p, **opts)
        self.assertEqual(len(self.calls), result.original_reads + result.target_reads)
        self.assertEqual(sum(c[2] for c in self.calls), result.original_bytes + result.target_bytes)
        self.assertLessEqual(len(self.calls), result.max_reads)
        self.assertLessEqual(sum(c[2] for c in self.calls), result.max_bytes)
        return result

    def test_mixed_history_one_original_per_digest(self):
        a, b, c = self.keys
        head = self.p.head
        sql = []
        self.p.db.set_trace_callback(sql.append)
        result = self.scrub()
        self.p.db.set_trace_callback(None)
        self.assertTrue(sql and all(q.lstrip().startswith('SELECT ') for q in sql))
        self.assertEqual(self.p.head, head)
        self.assertEqual(result.coverage.pins, tuple(self.pins))
        self.assertEqual(result.coverage.package_id, 'fixture')
        self.assertEqual(result.coverage.scope, 'test')
        self.assertEqual(result.coverage.leaves[a].references, (0, 1, 2, 4))
        self.assertEqual(result.coverage.leaves[b].references, (0, 3, 4))
        self.assertEqual(result.coverage.leaves[c].references, (1,))
        self.assertEqual(result.coverage.plan_entries[b], (0, 3))
        self.assertEqual(set(result.leaves), set(self.keys))
        self.assertEqual(Counter(k for role,k,n in self.calls if role == 'source'), Counter(self.keys))
        self.assertEqual((result.original_reads, result.target_reads), (3, 6))
        self.assertEqual((result.original_bytes, result.target_bytes), (4102, 4108))
        self.assertTrue(result.all_matched)
        self.assertFalse(result.partial or result.unchecked)
        self.assertEqual(result.authority, 'none')
        with self.assertRaises(TypeError):
            result.leaves[b] = None

    def test_every_read_cutoff_and_byte_boundaries(self):
        for limit in range(10):
            result = self.scrub(max_reads=limit)
            self.assertEqual(result.all_matched, limit == 9)
            self.assertEqual(bool(result.unchecked), limit < 9)
            self.assertEqual(result.partial, 2 <= limit < 9)
            if limit < 9:
                self.assertEqual(result.limit_hit, 'reads')
        for limit in (0, 4096, 8191, 8192, 8196, 8197, 8198, 8199, 8200, 8201, 8206, 8207, 8209, 8210):
            result = self.scrub(max_bytes=limit)
            self.assertEqual(result.all_matched, limit == 8210)
            if limit < 8210:
                self.assertEqual(result.limit_hit, 'bytes')
            if limit < 8192:
                self.assertFalse(self.calls)
        result = self.scrub(max_bytes=8199)
        self.assertEqual(result.unchecked, ('parity', 'new1', 'new2'))
        self.assertTrue(result.coverage.exact and result.partial)
        self.assertFalse(result.all_matched)

    def test_missing_malformed_and_stale_targets(self):
        del self.stages['new1'], self.store['new2']
        self.store['sole'] = replace(self.store['sole'], stage='old-attempt')
        self.store['parity'] = replace(self.store['parity'], data=b'xx')
        self.store['d0'] = replace(self.store['d0'], key=self.keys[2])
        r = self.scrub()
        self.assertEqual({c.location:c.outcome for b in r.leaves.values() for c in b.checks},
                         {'sole':'wrong_identity', 'd0':'wrong_identity', 'd1':'matched', 'parity':'mismatch',
                          'new1':'missing_stage', 'new2':'target_unavailable'})
        self.assertTrue(r.partial)
        self.assertFalse(r.all_matched)
        self.assertEqual(r.unchecked, ('new1',))
        r = self.scrub(stages={})
        self.assertEqual(len(r.unchecked), 6)
        self.assertFalse(self.calls or r.all_matched)

    def test_all_attempted_does_not_mean_matched(self):
        del self.store['parity']
        r = self.scrub()
        self.assertEqual(r.target_reads, 6)
        self.assertEqual(r.unconfirmed, ('parity',))
        self.assertFalse(r.unchecked or r.partial or r.all_matched)
        self.assertIsNone(r.limit_hit)

    def test_sparse_shared_and_empty_leaf(self):
        with MemoryPack('sparse') as p:
            with p.workspace(expected=p.head) as w:
                first = w.put('d', b'')
            empty = Pin(p.head, 'd', 'native', first)
            with p.workspace(expected=p.head) as w:
                rev = w.truncate('d', 1 << 40, layout='paged', expected=first)
            disk = Pin(p.head, 'd', 'native', rev)
            data = {_leaf(b''): b'', _leaf(bytes(PAGE)): bytes(PAGE)}
            entries = [(k, LeafPlan(len(v), (k,))) for k,v in data.items()]
            opts = dict(scope='s', stages={k: 's-' + k for k in data}, authorize=lambda _: True,
                        authorize_target=lambda *_: True, original=lambda k,n: data[k],
                        readback=lambda k,n: PieceReadback(k, k, 's-' + k, data[k]), max_reads=4)
            for limit in (0, 2*PAGE):
                with patch.object(p, 'block', wraps=p.block) as loads:
                    r = scrub_plans(p, p.id, [empty, disk, disk], entries, max_bytes=limit, **opts)
                    self.assertEqual(loads.call_count, 7)
                self.assertEqual(r.original_reads, 1 + bool(limit))
                self.assertEqual(r.target_reads, r.original_reads)
                self.assertEqual(r.all_matched, bool(limit))
                self.assertEqual(r.partial, not limit)

    def test_missing_source_never_uses_target(self):
        a, b, c = self.keys
        del self.originals[b]
        r = self.scrub(max_reads=6, max_bytes=8204)
        self.assertEqual(r.originals[b], 'source_unavailable')
        self.assertEqual(r.unchecked, ('d0', 'd1', 'parity'))
        self.assertTrue(r.leaves[a].all_matched and r.leaves[c].all_matched)
        self.assertFalse(r.all_matched)
        self.assertEqual(r.original_bytes, 4102)
        self.originals[a] = bytes(PAGE)
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            self.scrub()
        self.assertEqual(self.calls, [('source', a, PAGE)])

    def test_identical_replica_location_and_final_grant(self):
        # Preserve the expected bytes and stage, changing only the observed location.
        actual = self.store['new2']
        self.store['new2'] = replace(actual, location='new1')
        report = self.scrub()
        self.assertFalse(report.partial)
        self.assertFalse(report.all_matched)
        self.assertEqual(report.unconfirmed, ('new2',))
        self.assertEqual(report.leaves[self.keys[2]].checks[1].outcome, 'wrong_identity')

        self.store['new2'] = actual
        with self.assertRaises(PermissionError):
            self.scrub(authorize_target=lambda *_: len(self.calls) < 9)
        self.assertEqual(len(self.calls), 9)
        self.assertEqual(self.calls[-1], ('target', 'new2', 3))

    def test_revocation_and_interruption_abort(self):
        for count in (0, 1, 2, 3, 4):
            grants = iter([True]*count + [False])
            with self.assertRaises(PermissionError):
                self.scrub(authorize=lambda _: next(grants))
            self.assertEqual(len(self.calls), (count + 1)//2)
        grants = iter((True, False))
        with self.assertRaises(PermissionError):
            self.scrub(authorize_target=lambda *_: next(grants))
        self.assertEqual(len(self.calls), 2)
        del self.originals[self.keys[0]]
        grants = iter((True, False))
        with self.assertRaises(PermissionError):
            self.scrub(authorize=lambda _: next(grants))
        self.assertEqual(len(self.calls), 1)
        def stop(*args):
            raise InterruptedError('stop')
        with self.assertRaises(InterruptedError):
            self.scrub(original=stop)

    def test_fail_before_external_callbacks(self):
        bad = [replace(self.pins[0], revision=self.pins[1].revision)]
        for opts in (dict(pins=bad), dict(expected_package='other'), dict(scope=''), dict(max_blocks=1),
                     dict(entries=[]), dict(entries=self.entries[:2]), dict(entries=dict(self.entries)),
                     dict(entries=self.entries + [(_leaf(b'extra'), LeafPlan(5, ('extra',)))]),
                     dict(entries=[self.entries[0], (self.keys[0], LeafPlan(3, ('sole',))), self.entries[2]]),
                     dict(entries=self.entries + [(self.keys[1], LeafPlan(3, ('x',)))]),
                     dict(stages={'elsewhere':'s'}), dict(stages={'new1':'s','sole':'s'}),
                     dict(max_reads=True), dict(max_reads=-1), dict(max_reads=73729),
                     dict(max_bytes=None), dict(max_bytes=-1), dict(max_bytes=73728*65536+1)):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.scrub(**opts)
            self.assertFalse(self.calls)
        with patch.object(self.p, 'blocks', self.fail), self.assertRaises(ValueError):
            self.scrub()
        self.assertFalse(self.calls)


if __name__ == '__main__':
    unittest.main()
