# SPDX-License-Identifier: MIT
"""Relayout preserves an odd tail and its selected historical restrictions."""

import unittest

from ozma_sdk.ozmapack import CHUNK
from ozma_sdk.ozmapack_cache_projection import Declaration, project_cache_claims
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_relayout_estimate import estimate_relayout
from ozma_sdk.ozmapack_requirements import Request, Requirement, project
from test_ozmapack_layouts import MemoryPack


class RelayoutHistory(unittest.TestCase):
    def test_shared_tail_partition_disagreement_despite_unanimous_allow(self):
        with MemoryPack() as p:
            data = b'a' * CHUNK + b'odd'
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', data, layout='stream')
            old = Pin(p.head, 'x', 'native', rev)
            estimate = estimate_relayout(p, p.id, old, layout='paged', max_bytes=len(data),
                                         max_blocks=64, max_operations=256)
            with p.workspace(expected=estimate.catalog_head) as w:
                new = w.relayout('x', layout='paged', expected=rev, max_bytes=len(data))
            self.assertEqual(p.resolve('x').root, estimate.root)
            current = Pin(p.head, 'x', 'native', new)
            allow = (('ram', 'allow'),)
            requests = [Request(old, Requirement('old', (('a', 'b'),), allow)),
                        Request(current, Requirement('new', (('a',),), allow))]
            report = project(p, p.id, requests, scopes=('ram',))
            claims = project_cache_claims(p, p.id, [Declaration(requests[0], 'cold'),
                                                   Declaration(requests[1], 'hot')],
                                          scopes=('ram',), scope='ram', partitions=('cold', 'hot'))
            shared, = [k for k, v in claims.leaves.items() if v.references == (0, 1)]
            self.assertEqual(p.block(shared), b'odd')
            losses = report['blocks'][shared]['survival']
            self.assertEqual({s['simultaneous_losses']: s['requested_by'] for s in losses},
                             {('a', 'b'): [0], ('a',): [1]})
            self.assertEqual(claims.leaves[shared].allowed, (0, 1))
            self.assertTrue(claims.leaves[shared].partition_conflict)
            self.assertEqual([v for k, v in claims.claims if k == shared], [None, None])
