# SPDX-License-Identifier: MIT
from dataclasses import replace
import unittest

from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_plan_scrub import scrub_plans, scrub_plans_large
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable
from test_ozmapack_layouts import MemoryPack


class LargeScrub(unittest.TestCase):
    def setUp(self):
        self.p = p = self.enterContext(MemoryPack())
        with p.workspace(expected=p.head) as w:
            rev = w.put('log', b'abc', layout='grouped')
        pin = Pin(p.head, 'log', 'native', rev)
        with p.workspace(expected=p.head) as w:
            w.retire('log')
        self.key = key = _leaf(b'abc')
        self.calls = []
        self.target = PieceReadback(key, 'copy', 'stage', b'abc')
        entry = (key, LeafPlan(3, ('copy',)))
        self.opts = dict(expected_package=p.id, pins=[pin, pin], entries=[entry, entry], scope='test',
                         stages={'copy': 'stage'}, authorize=lambda k: k == key,
                         authorize_target=lambda k, loc, stage: (k, loc, stage) == (key, 'copy', 'stage'),
                         original=self.source, readback=self.readback, max_reads=2, max_bytes=6,
                         max_blocks=3, max_edges=2, max_memberships=6)

    def source(self, key, n):
        self.calls.append('source')
        return b'abc'

    def readback(self, loc, n):
        self.calls.append('target')
        return self.target

    def run_large(self, **changes):
        self.calls.clear()
        return scrub_plans_large(self.p, **(self.opts | changes))

    def test_shared_history_and_default_parity(self):
        actual = self.run_large()
        self.assertEqual(self.calls, ['source', 'target'])
        self.assertEqual(actual.coverage.leaves[self.key].references, (0, 1))
        self.assertEqual(actual.coverage.plan_entries[self.key], (0, 1))
        self.assertTrue(actual.all_matched)
        self.assertEqual(actual.authority, 'none')
        opts = self.opts.copy()
        del opts['max_edges'], opts['max_memberships']
        self.assertEqual(actual, scrub_plans(self.p, **opts))

    def test_stale_and_inconclusive(self):
        target = self.target
        for change in (dict(key='0'*64), dict(location='elsewhere'), dict(stage='old'), dict(data=b'bad')):
            self.target = replace(target, **change)
            report = self.run_large()
            self.assertFalse(report.partial or report.all_matched)
            self.assertEqual(report.unconfirmed, ('copy',))
            self.assertEqual(report.leaves[self.key].checks[0].outcome,
                             'mismatch' if 'data' in change else 'wrong_identity')

        def absent(*args):
            raise Unavailable()

        for opts in (dict(max_reads=1), dict(max_bytes=5), dict(stages={}),
                     dict(original=absent), dict(readback=absent)):
            report = self.run_large(**opts)
            self.assertFalse(report.all_matched)
            self.assertEqual(report.unconfirmed, ('copy',))
            self.assertEqual(report.authority, 'none')

    def test_grants_before_and_after(self):
        for name, count, calls in [('authorize', 0, []), ('authorize', 1, ['source']),
                                   ('authorize_target', 0, ['source']),
                                   ('authorize_target', 1, ['source', 'target']),
                                   ('authorize', 3, ['source', 'target'])]:
            grants = iter([True]*count + [False])
            with self.assertRaises(PermissionError):
                self.run_large(**{name: lambda *args: next(grants)})
            self.assertEqual(self.calls, calls)

    def test_required_limits_and_refusal_before_callbacks(self):
        def forbidden(*args):
            self.fail('external callback before preflight')

        self.opts.update(authorize=forbidden, original=forbidden, authorize_target=forbidden,
                         readback=lambda *args: forbidden())
        for name, cap in [('max_blocks', 32768), ('max_edges', 262144), ('max_memberships', 262144),
                          ('max_reads', 73728), ('max_bytes', 73728*65536)]:
            opts = self.opts.copy()
            del opts[name]
            with self.assertRaises(TypeError):
                scrub_plans_large(self.p, **opts)
            for value in (False, None, -1, cap+1):
                with self.assertRaises(ValueError):
                    self.run_large(**{name: value})
        stale = replace(self.opts['pins'][0], revision='0'*64)
        for opts in (dict(expected_package='other'), dict(pins=[stale]), dict(entries=[]),
                     dict(entries=[(self.key, LeafPlan(2, ('copy',)))]), dict(max_blocks=2),
                     dict(max_edges=1), dict(max_memberships=5), dict(stages={'unknown': 'stage'})):
            with self.assertRaises(ValueError):
                self.run_large(**opts)
