# SPDX-License-Identifier: MIT
from dataclasses import fields, replace
import unittest
from unittest.mock import patch

from ozma_sdk import ozmapack_joint_comparison as jc
from ozma_sdk.ozmapack_dependencies import Pin
from test_ozmapack_layouts import MemoryPack


class JointComparison(unittest.TestCase):
    def setUp(self):
        self.pack = p = self.enterContext(MemoryPack())
        with p.workspace(expected=p.head) as writer:
            rev = writer.put('log', b'x' * 4096 + b'y')
        self.source = jc.Source(p.id, p.head, Pin(p.head, 'log', 'native', rev), p.resolve('log').root)
        self.limits = dict(layouts=('stream', 'paged'), max_bytes=8194, max_blocks=16, max_operations=64)
        self.snapshot = jc.measure_layouts(p, self.source, **self.limits)
        self.work = jc.Workload(self.source, 'a'*64, 'b'*64, 8192, 2, 8194)
        stream, paged = (o.estimate.root for o in self.snapshot.comparison.options)
        a = jc.Pair('stream', stream, stream, '1'*64, 'c'*64)
        b = jc.Pair('paged', paged, paged, '2'*64, 'd'*64)
        self.pairs = (a, b, replace(b, cache='3'*64))
        # Two full scans of a single stream leaf or two paged leaves.
        first = jc.Observation(self.work, a, True, 2, 8194, 2, 0, 2, 2, 8194, 2, 0, 8194, 8194, 0, 0)
        second = jc.Observation(self.work, b, True, 2, 8194, 4, 2, 2, 2, 4097, 3, 1, 8193, 4097, 4097, 0)
        self.obs = (first, second, replace(second, pair=self.pairs[2]))
        self.caps = jc.Costs(*([2**63-1] * len(fields(jc.Costs))))

    def compare(self, **overrides):
        args = dict(snapshot=self.snapshot, workload=self.work, candidates=self.pairs,
                    observations=self.obs, objective='piece_bytes', ceilings=self.caps)
        with patch.object(jc, 'compare_layouts', side_effect=AssertionError('second traversal')):
            result = jc.compare_pairs(**(args | overrides))
        self.assertEqual(result.authority, 'none')
        return result

    def test_inclusive_limits_and_ties(self):
        caps = replace(self.caps, piece_bytes=4097, piece_attempts=3)
        result = self.compare(ceilings=caps, observations=self.obs[::-1])
        self.assertEqual((result.outcome, result.minima), ('tied', self.pairs[1:]))
        self.assertEqual(result.rows[0].excluded_by, ('piece_bytes',))
        self.assertEqual(self.compare(ceilings=replace(caps, piece_attempts=2)).outcome, 'infeasible')
        for f in fields(jc.Costs):
            costs = [getattr(r.costs, f.name) for r in result.rows]
            expected = tuple(p for p, v in zip(self.pairs, costs) if v == min(costs))
            self.assertEqual(self.compare(objective=f.name).minima, expected)
        self.assertEqual(self.compare(objective='new_bytes').outcome, 'unique')

    def test_incomplete_evidence_and_traversal_limits(self):
        for key in ('max_bytes', 'max_blocks', 'max_operations'):
            snap = jc.measure_layouts(self.pack, self.source, **(self.limits | {key: 0}))
            self.assertIsNone(snap.comparison)
            self.assertEqual(self.compare(snapshot=snap).outcome, 'insufficient_evidence')
        for obs in (self.obs[:-1], (replace(self.obs[0], complete=False), *self.obs[1:])):
            result = self.compare(observations=obs)
            self.assertEqual((result.outcome, result.rows, result.minima), ('insufficient_evidence', (), ()))

    def test_cold_supply_and_per_leaf_fetch_bounds(self):
        def check(obs, valid=False):
            work = replace(self.work, logical_bytes=obs.verified_bytes)
            args = dict(workload=work, candidates=[obs.pair], observations=[replace(obs, workload=work)])
            if valid:
                self.assertEqual(self.compare(**args).outcome, 'unique')
            else:
                with self.assertRaisesRegex(ValueError, 'inconsistent'):
                    self.compare(**args)

        one = replace(self.obs[0], verified_bytes=2, hits=1, scan_calls=1, provider_calls=1,
                      provider_bytes=1, peak_bytes=1, piece_attempts=1, piece_bytes=1, requested_piece_bytes=1)
        check(one, valid=True)
        check(replace(one, verified_bytes=3))
        check(replace(one, verified_bytes=7, provider_bytes=5, piece_bytes=5, requested_piece_bytes=5))
        # A 4096-byte hit followed by a one-byte tail can leave just the tail resident.
        transient = replace(self.obs[1], verified_bytes=8193, hits=1, leaf_demands=3, peak_bytes=4096)
        check(transient, valid=True)
        check(replace(transient, peak_bytes=1))
        check(replace(one, provider_bytes=5, piece_bytes=6, requested_piece_bytes=6))
        check(replace(one, piece_attempts=2, piece_bytes=3, requested_piece_bytes=3))
        check(replace(one, piece_attempts=2, unavailable=1, requested_piece_bytes=3))
        # A 4096-byte page and one-byte tail, each retrieved on attempt 32.
        full = replace(self.obs[1], piece_attempts=64, unavailable=62, requested_piece_bytes=32*4097)
        check(full, valid=True)
        check(replace(full, requested_piece_bytes=32*4097+1))
        check(replace(full, piece_bytes=4098))

    def test_reject_inconsistent_identity_or_counts(self):
        a = self.obs[0]
        for change in (dict(hits=True), dict(peak_bytes=8193), dict(verified_bytes=8193),
                       dict(piece_attempts=0), dict(piece_bytes=1), dict(provider_calls=3),
                       dict(workload=replace(self.work, permissions='f'*64)),
                       dict(pair=replace(a.pair, protection='e'*64))):
            with self.assertRaises(ValueError):
                self.compare(observations=(replace(a, **change), *self.obs[1:]))
        with self.assertRaises(ValueError):
            self.compare(observations=(*self.obs[:2], replace(self.obs[2], edit_bytes=1)))
        with self.assertRaises(ValueError):
            self.compare(candidates=(a.pair, *self.pairs[:2]))
        with self.assertRaises(ValueError):
            self.compare(ceilings=replace(self.caps, piece_bytes=-1))
        with self.assertRaises(ValueError):
            jc.measure_layouts(self.pack, replace(self.source, root='e'*64), **self.limits)
