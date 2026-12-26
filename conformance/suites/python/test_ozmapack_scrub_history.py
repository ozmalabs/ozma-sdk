# SPDX-License-Identifier: MIT
"""A passing prefix and readable leaves can hide two unconfirmed targets."""

import unittest

from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_plan_scrub import scrub_plans
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup, leaf_reader
from test_ozmapack_layouts import MemoryPack


class ScrubHistory(unittest.TestCase):
    def test_unused_parity_and_retired_replica(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('old', b'old')
                live = w.put('live', b'odd')
            retained = Pin(p.head, 'old', 'native', rev)
            with p.workspace(expected=p.head) as w:
                w.retire('old')
            current = Pin(p.head, 'live', 'native', live)
            originals = {_leaf(b'odd'): b'odd', _leaf(b'old'): b'old'}
            plans = {_leaf(b'odd'): LeafPlan(3, groups=(XorGroup('g', ('a', 'b', 'p')),)),
                     _leaf(b'old'): LeafPlan(3, ('first', 'missing'))}
            staged = {}
            stages = {}
            for key, plan in plans.items():
                for loc, data in prepare_leaf(key, originals[key], plan=plan).items():
                    stages[loc] = 'attempt-' + loc
                    if loc != 'missing':
                        staged[loc] = PieceReadback(key, loc, stages[loc], b'xx' if loc == 'p' else data)

            def readback(loc, size):
                if loc not in staged:
                    raise Unavailable()
                return staged[loc]

            read = leaf_reader(authorize=plans.__contains__, plan=plans.__getitem__,
                               fetch=lambda loc, n: readback(loc, n).data)
            self.assertEqual([read(k) for k in plans], [b'odd', b'old'])
            opts = dict(scope='test', stages=stages, authorize=plans.__contains__,
                        original=lambda k, n: originals[k], authorize_target=lambda *_: True,
                        readback=readback, max_bytes=18)
            args = (p, p.id, [current, retained], list(plans.items()))
            sample = scrub_plans(*args, max_reads=3, **opts)
            self.assertTrue(sample.partial)
            self.assertFalse(sample.all_matched)
            self.assertEqual(sample.unchecked, ('p', 'first', 'missing'))
            full = scrub_plans(*args, max_reads=7, **opts)
            self.assertFalse(full.unchecked or full.all_matched)
            self.assertEqual(full.unconfirmed, ('p', 'missing'))
            self.assertEqual(full.leaves[_leaf(b'odd')].checks[-1].outcome, 'mismatch')
            self.assertEqual(full.leaves[_leaf(b'old')].checks[-1].outcome, 'target_unavailable')
            self.assertEqual((sample.authority, full.authority), ('none', 'none'))
