# SPDX-License-Identifier: MIT
"""Synthetic stores and independent input bytes. No writes by the checker."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from ozma_sdk.ozmapack import CHUNK, _leaf
from ozma_sdk.ozmapack_batch_readback import BatchReadback, check_staged_pieces
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup
from ozma_sdk.ozmapack_source_readback import check_staged_from_source


class SourceReadback(unittest.TestCase):
    def setUp(self):
        self.raw = b'abcde'
        self.key = _leaf(self.raw)
        self.plan = LeafPlan(5, ('copy',), (XorGroup('one', ('d0', 'd1', 'p')),))
        self.values = {'copy': b'abcde', 'd0': b'abc', 'd1': b'de\0', 'p': b'\x05\x07c'}
        self.stages = {loc: 'stage-' + loc for loc in self.values}
        self.store = {loc: PieceReadback(self.key, loc, self.stages[loc], data)
                      for loc, data in self.values.items()}
        self.events = []

    def grant(self, key):
        self.events.append('leaf')
        return key == self.key

    def target(self, key, loc, stage):
        self.events.append(('grant', loc))
        return key == self.key and stage == 'stage-' + loc

    def read(self, loc, size):
        self.events.append(('read', loc))
        self.assertEqual(size, len(self.values[loc]))
        if loc not in self.store:
            raise Unavailable('absent')
        return self.store[loc]

    def run_view(self, *, batch=False, **changes):
        self.events.clear()
        opts = dict(key=self.key, plan=self.plan, stages=self.stages, authorize=self.grant,
                    authorize_target=self.target, readback=self.read)
        opts.update(changes)
        if batch:
            return check_staged_pieces(fetch=lambda loc, n: self.values[loc], **opts)
        opts.setdefault('original', self.raw)
        return check_staged_from_source(**opts)

    def test_sole_replica_requires_no_sibling(self):
        opts = dict(plan=LeafPlan(5, ('copy',)), stages={'copy': 'stage-copy'})
        other = self.run_view(batch=True, **opts)
        self.assertEqual(other.checks[0].outcome, 'source_unavailable')
        self.assertEqual(other.checks[0].target_reads, 0)
        checked = self.run_view(**opts)
        self.assertIsInstance(checked, BatchReadback)
        self.assertTrue(checked.all_matched)
        self.assertEqual((checked.checks[0].source_fetches, checked.checks[0].target_reads), (0, 1))
        self.store['copy'] = replace(self.store['copy'], data=b'abcdf')
        self.assertEqual(self.run_view(**opts).checks[0].outcome, 'mismatch')

    def test_odd_tail_prepared_once_fresh_grants_and_batch_equivalence(self):
        with patch('ozma_sdk.ozmapack_source_readback.prepare_leaf', wraps=prepare_leaf) as prepare:
            checked = self.run_view()
            prepare.assert_called_once_with(self.key, self.raw, plan=self.plan)
        self.assertTrue(checked.all_matched)
        expected = []
        for loc in self.values:
            expected.extend(['leaf', ('grant', loc), ('read', loc), 'leaf', ('grant', loc)])
        self.assertEqual(self.events, expected)
        other = self.run_view(batch=True)
        self.assertEqual(sum(c.source_fetches for c in other.checks), 5)
        self.assertEqual(checked.checks, tuple(replace(c, source_fetches=0) for c in other.checks))
        self.store['p'] = replace(self.store['p'], data=b'bad')
        for batch in (True, False):
            result = self.run_view(batch=batch)
            self.assertFalse(result.all_matched)
            self.assertEqual([c.outcome for c in result.checks], ['matched']*3 + ['mismatch'])

    def test_stage_identity_and_exact_bytes(self):
        for loc, change in zip(self.store, (dict(key=_leaf(b'other')), dict(location='d1'),
                                           dict(stage='old'), dict(data=bytearray(self.values['p'])))):
            self.store[loc] = replace(self.store[loc], **change)
        self.assertEqual([c.outcome for c in self.run_view().checks], ['wrong_identity']*3 + ['mismatch'])
        for bad in (b'abc', b'abcde!', b'xxxxx'):
            self.store['copy'] = PieceReadback(self.key, 'copy', 'stage-copy', bad)
            self.assertEqual(self.run_view().checks[0].outcome, 'mismatch')

    def test_missing_and_budget(self):
        del self.stages['d0'], self.store['copy']
        result = self.run_view(max_total_reads=2)
        self.assertEqual([c.outcome for c in result.checks],
                         ['target_unavailable', 'missing_stage', 'matched', 'total_limit'])
        self.assertEqual([c.target_reads for c in result.checks], [1, 0, 1, 0])
        self.assertEqual(len(self.events), 10)
        self.assertFalse(self.run_view(stages={}).all_matched)
        self.assertFalse(self.events)

    def test_revoke_before_after_and_between(self):
        for callback in ('authorize', 'authorize_target'):
            for index in (0, 1, 2, 3):
                grants = iter([True]*index + [False])
                with self.assertRaises(PermissionError):
                    self.run_view(**{callback: lambda *_: next(grants)})
                self.assertEqual(sum(e[0] == 'read' for e in self.events), (index + 1)//2)
            with self.assertRaises(PermissionError):
                self.run_view(**{callback: lambda *_: 1})
            del self.store['copy']
            grants = iter((True, False))
            with self.assertRaises(PermissionError):
                self.run_view(**{callback: lambda *_: next(grants)})
            self.store['copy'] = PieceReadback(self.key, 'copy', 'stage-copy', self.raw)

    def test_repeated_checks_do_not_inherit_grants_or_stage_identity(self):
        live = True
        opts = dict(plan=LeafPlan(5, ('copy',)), stages={'copy': 'stage-copy'},
                    authorize_target=lambda *_: live)
        self.assertTrue(self.run_view(**opts).all_matched)
        live = False
        with self.assertRaises(PermissionError):
            self.run_view(**opts)
        self.assertEqual(self.events, ['leaf'])
        live = True
        opts['stages']['copy'] = 'next-attempt'
        self.assertEqual(self.run_view(**opts).checks[0].outcome, 'wrong_identity')
        self.store['copy'] = replace(self.store['copy'], stage='next-attempt')
        self.assertTrue(self.run_view(**opts).all_matched)

    def test_callback_errors_propagate(self):
        for callback in ('authorize', 'authorize_target', 'readback'):
            for error in (PermissionError, InterruptedError, ValueError, TimeoutError, Unavailable):
                if callback == 'readback' and error == Unavailable:
                    continue

                def fail(*args):
                    raise error('stop')

                with self.assertRaisesRegex(error, 'stop'):
                    self.run_view(**{callback: fail})

    def test_invalid_input_precedes_target_access(self):
        for opts in (dict(key=_leaf(b'other')), dict(key=None), dict(original=b'abcdf'),
                     dict(original=b'abcd'), dict(original=bytearray(self.raw)), dict(plan=LeafPlan(5)),
                     dict(plan=LeafPlan(5, ('x', 'x'))), dict(plan=LeafPlan(5, groups=(XorGroup('g', ('a', None, 'b')),))),
                     dict(stages={'unknown': 'stage'}), dict(stages={'d0': 'a', 'p': 'a'}),
                     dict(stages={'d1': ''}), dict(stages=[]), dict(max_total_reads=0),
                     dict(max_total_reads=True), dict(max_total_reads=33), dict(readback=None)):
            with self.assertRaises((ValueError, TypeError)):
                self.run_view(**opts)
            self.assertFalse(self.events)

    def test_zero_and_maximum_bounds(self):
        for n in (0, CHUNK):
            raw = bytes(n)
            key = _leaf(raw)
            stages = {str(i): f'attempt-{i}' for i in range(32)}
            plan = LeafPlan(n, tuple(stages))
            for budget in (31, 32):
                result = check_staged_from_source(key, raw, plan=plan, stages=stages,
                    authorize=lambda _: True, authorize_target=lambda *_: True, max_total_reads=budget,
                    readback=lambda loc, size: PieceReadback(key, loc, stages[loc], bytes(size)))
                self.assertEqual(result.all_matched, budget == 32)
                self.assertEqual(sum(c.target_reads for c in result.checks), budget)
                self.assertEqual(sum(c.source_fetches for c in result.checks), 0)


if __name__ == '__main__':
    unittest.main()
