# SPDX-License-Identifier: MIT
"""Small synthetic stores, with separate surviving and freshly staged reads."""

import unittest
from dataclasses import replace

from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_batch_readback import check_staged_pieces
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup, leaf_reader


class Batch(unittest.TestCase):
    def setUp(self):
        self.raw = b'abcde'
        self.key = _leaf(self.raw)
        self.plan = LeafPlan(5, ('copy',), (XorGroup('g', ('d0', 'd1', 'p')),))
        self.sources = dict(prepare_leaf(self.key, self.raw, plan=self.plan))
        self.stages = {loc: 'attempt-' + loc for loc in self.sources}
        self.observed = {loc: PieceReadback(self.key, loc, self.stages[loc], data)
                         for loc, data in self.sources.items()}
        self.calls = []
        self.grants = []
        self.live = True

    def grant(self, key, loc, stage):
        self.assertEqual(key, self.key)
        self.assertEqual(stage, 'attempt-' + loc)
        self.grants.append(loc)
        return self.live

    def fetch(self, loc, n):
        self.assertNotEqual(loc, self.grants[-1])
        self.calls.append(('source', loc, n))
        if loc not in self.sources:
            raise Unavailable()
        return self.sources[loc]

    def read(self, loc, n):
        self.assertEqual(loc, self.grants[-1])
        self.calls.append(('target', loc, n))
        if loc not in self.observed:
            raise Unavailable()
        return self.observed[loc]

    def run_check(self, **kwargs):
        opts = dict(key=self.key, plan=self.plan, stages=self.stages, authorize=lambda k: k == self.key,
                    fetch=self.fetch, authorize_target=self.grant, readback=self.read)
        opts.update(kwargs)
        self.calls.clear()
        self.grants.clear()
        return check_staged_pieces(**opts)

    def test_every_slot_including_unused_parity(self):
        result = self.run_check(max_total_reads=9)
        self.assertTrue(result.all_matched)
        self.assertEqual([c.location for c in result.checks], ['copy', 'd0', 'd1', 'p'])
        self.assertEqual([c.source_fetches for c in result.checks], [2, 1, 1, 1])
        self.assertEqual([c.target_reads for c in result.checks], [1]*4)
        self.assertEqual(len(self.calls), 9)
        self.assertEqual(self.calls[-1], ('target', 'p', 3))
        self.observed['p'] = replace(self.observed['p'], data=b'bad')
        fetched = []

        def ordinary(loc, size):
            fetched.append(loc)
            return self.observed[loc].data

        read = leaf_reader(authorize=lambda _: True, plan=lambda _: self.plan, fetch=ordinary)
        self.assertEqual(read(self.key), self.raw)
        self.assertEqual(fetched, ['copy'])
        result = self.run_check()
        self.assertFalse(result.all_matched)
        self.assertEqual([c.outcome for c in result.checks], ['matched']*3 + ['mismatch'])

    def test_partial_stale_and_unavailable(self):
        del self.stages['d0'], self.observed['d1']
        self.observed['copy'] = replace(self.observed['copy'], stage='prior')
        result = self.run_check()
        self.assertFalse(result.all_matched)
        self.assertEqual([c.outcome for c in result.checks],
                         ['wrong_identity', 'missing_stage', 'target_unavailable', 'matched'])
        self.assertNotIn('d0', self.grants)
        self.assertEqual([c.target_reads for c in result.checks], [1, 0, 1, 1])
        self.assertEqual(result.checks[0].stage, 'attempt-copy')
        result = self.run_check(stages={})
        self.assertFalse(result.all_matched)
        self.assertFalse(self.grants or self.calls)

    def test_wrong_leaf_location_length_and_corrupt_data(self):
        for loc, change in zip(self.observed, (dict(key=_leaf(b'other')), dict(location='d1'),
                                               dict(data=b''), dict(data=b'overlong'))):
            self.observed[loc] = replace(self.observed[loc], **change)
        result = self.run_check()
        self.assertEqual([c.outcome for c in result.checks], ['wrong_identity']*2 + ['mismatch']*2)

    def test_missing_sources_do_not_use_targets(self):
        self.sources = {'copy': b'wrong', 'p': self.sources['p']}
        result = self.run_check()
        self.assertEqual([c.outcome for c in result.checks], ['source_unavailable']*4)
        self.assertEqual([c.source_fetches for c in result.checks], [3]*4)
        self.assertFalse(any(c.target_reads for c in result.checks))
        self.assertFalse(result.all_matched)

    def test_total_budget_counts_misses_and_target_attempts(self):
        for limit in range(1, 10):
            result = self.run_check(max_total_reads=limit)
            self.assertEqual(len(self.calls), limit)
            self.assertEqual(sum(c.source_fetches + c.target_reads for c in result.checks), limit)
            self.assertEqual(result.all_matched, limit == 9)
            if limit < 9:
                self.assertEqual(result.checks[-1].outcome, 'total_limit')
        del self.sources['d0'], self.observed['copy']
        result = self.run_check(max_total_reads=4)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual([c.outcome for c in result.checks], ['target_unavailable'] + ['total_limit']*3)
        result = self.run_check(max_fetches=1)
        self.assertEqual([c.outcome for c in result.checks], ['source_limit'] + ['matched']*3)

    def test_live_denial_and_interruption_abort(self):
        def revoke(loc, n):
            item = self.read(loc, n)
            self.live = False
            return item

        with self.assertRaises(PermissionError):
            self.run_check(readback=revoke)
        self.assertEqual(len(self.calls), 3)
        self.live = True
        for error in (PermissionError, InterruptedError, TimeoutError, ValueError):
            def stop(*args):
                raise error('stop')
            for callback in ('authorize', 'fetch', 'authorize_target', 'readback'):
                with self.assertRaisesRegex(error, 'stop'):
                    self.run_check(**{callback: stop})
        for callback in ('authorize', 'authorize_target'):
            with self.assertRaises(PermissionError):
                self.run_check(**{callback: lambda *_: 1})
            self.assertFalse(self.calls)

    def test_invalid_inputs_fail_before_reads(self):
        same = self.fetch
        for opts in (dict(stages={'extra': 'id'}), dict(stages={'p': 'id','copy': 'id'}),
                     dict(stages={'p': ''}), dict(stages=[]), dict(key='invalid'),
                     dict(plan=LeafPlan(5)), dict(plan=LeafPlan(5, ('p', 'p'))),
                     dict(plan=LeafPlan(5, groups=(XorGroup('g', ('a', 'b', None)),))),
                     dict(readback=None), dict(fetch=same, readback=same), dict(max_fetches=33),
                     dict(max_total_reads=True), dict(max_total_reads=1025), dict(max_total_reads=0)):
            with self.assertRaises((ValueError, TypeError)):
                self.run_check(**opts)
            self.assertFalse(self.calls or self.grants)

    def test_bare_group_odd_tail_and_empty(self):
        for raw in (b'abcde', b''):
            key = _leaf(raw)
            plan = LeafPlan(len(raw), groups=self.plan.groups)
            data = prepare_leaf(key, raw, plan=plan)
            stages = {loc: 'check-' + loc for loc in data}
            result = check_staged_pieces(key, plan=plan, stages=stages, authorize=lambda _: True,
                authorize_target=lambda *_: True, fetch=lambda loc, n: data[loc],
                readback=lambda loc, n: PieceReadback(key, loc, stages[loc], data[loc]), max_total_reads=9)
            self.assertTrue(result.all_matched)
            self.assertEqual([c.source_fetches for c in result.checks], [2, 2, 2])

    def test_multiple_groups_and_malformed_target(self):
        self.plan = LeafPlan(5, groups=(self.plan.groups[0], XorGroup('other', ('x', 'y', 'z'))))
        self.sources = dict(prepare_leaf(self.key, self.raw, plan=self.plan))
        self.stages = {loc: 'attempt-' + loc for loc in self.sources}
        self.observed = {loc: PieceReadback(self.key, loc, self.stages[loc], data)
                         for loc, data in self.sources.items()}
        self.observed['p'] = None
        self.observed['z'] = replace(self.observed['z'], data=b'bad')
        result = self.run_check()
        self.assertEqual([c.outcome for c in result.checks],
                         ['matched', 'matched', 'wrong_identity', 'matched', 'matched', 'mismatch'])
        self.assertEqual([call[1] for call in self.calls if call[0] == 'target'], list(self.stages))

    def test_full_32_slot_budget(self):
        # Only the final attempted source for each slot returns usable bytes.
        self.plan = LeafPlan(5, tuple(str(i) for i in range(32)))
        self.stages = {loc: 'attempt-' + loc for loc in self.plan.copies}
        self.observed = {loc: PieceReadback(self.key, loc, stage, self.raw) for loc, stage in self.stages.items()}

        def last(loc, n):
            self.assertNotEqual(loc, self.grants[-1])
            self.calls.append(('source', loc, n))
            if len(self.calls) % 32 != 31:
                raise Unavailable()
            return self.raw

        for limit in (1023, 1024):
            result = self.run_check(fetch=last, max_fetches=31, max_total_reads=limit)
            self.assertEqual(len(self.calls), limit)
            self.assertEqual(result.all_matched, limit == 1024)
            self.assertEqual(result.checks[-1].target_reads, limit - 1023)


if __name__ == '__main__':
    unittest.main()
