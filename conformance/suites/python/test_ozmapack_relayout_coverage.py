# SPDX-License-Identifier: MIT
"""Relayout can restore revision identity without restoring generation evidence."""

import unittest

from ozma_sdk.ozmapack import CHUNK, PAGE, _leaf
from ozma_sdk.ozmapack_cache_projection import Declaration, project_cache_claims
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_plan_coverage import plan_coverage
from ozma_sdk.ozmapack_protection import Binding, Observation, assess_resource, identify
from ozma_sdk.ozmapack_reader import LeafPlan
from ozma_sdk.ozmapack_requirements import Request, Requirement
from test_ozmapack_layouts import MemoryPack


class RelayoutCoverage(unittest.TestCase):
    def test_shared_tail_and_returned_revision(self):
        pages = [bytes([i]) * PAGE for i in range(CHUNK // PAGE)]
        data = b''.join(pages) + b'odd'
        tail, region = _leaf(b'odd'), _leaf(data[:CHUNK])
        original = [(_leaf(b), LeafPlan(len(b), (_leaf(b),))) for b in pages + [b'odd']]
        both = original + [(region, LeafPlan(CHUNK, ('stream',)))]
        pins, declarations = [], []
        with MemoryPack() as p:
            for i, layout in enumerate(('paged', 'stream', 'paged')):
                with p.workspace(expected=p.head) as w:
                    if not i:
                        rev = w.put('file', data, layout=layout)
                        w.put('alias', data, layout='paged')
                    else:
                        rev = w.relayout('file', expected=pins[-1].revision, layout=layout, max_bytes=len(data))
                pin = Pin(p.head, 'file', 'native', rev)
                pins.append(pin)
                rule = Requirement(str(i), (), (('ram', 'allow' if i else 'deny'),))
                declarations.append(Declaration(Request(pin, rule), 'index'))
                current = plan_coverage(p, p.id, [pin], original, scope='test')
                self.assertEqual(current.exact, i != 1)
                if i == 1:
                    self.assertEqual(current.missing, (region,))
                    self.assertEqual(set(current.extra), set(map(_leaf, pages)))
                retained = plan_coverage(p, p.id, pins, both if i else original, scope='test')
                self.assertTrue(retained.exact)
                self.assertEqual(retained.leaves[tail].references, tuple(range(i + 1)))
                claims = project_cache_claims(p, p.id, declarations, scopes=('ram',),
                                              scope='ram', partitions=('index',))
                self.assertEqual(claims.claims.count((tail, None)), i + 1)
                if i:
                    self.assertEqual(claims.leaves[region].owner, 'index')
                    self.assertTrue(claims.leaves[tail].permission_conflict)
            self.assertEqual(pins[0].revision, pins[2].revision)
            self.assertNotEqual(pins[0].generation, pins[2].generation)
            stream_only = plan_coverage(p, p.id, [pins[2]], both[-2:], scope='test')
            self.assertEqual(set(stream_only.missing), set(map(_leaf, pages)))
            self.assertEqual(stream_only.extra, (region,))
            self.assertEqual(p.resolve('alias').root, retained.roots[0])
            selected = project_cache_claims(p, p.id, declarations[-1:], scopes=('ram',),
                                            scope='ram', partitions=('index',))
            self.assertEqual(selected.leaves[tail].owner, 'index')
            self.assertEqual(selected.authority, 'none')
            alias = Pin(p.head, 'alias', 'native', p.resolve('alias').revision)
            denied = Declaration(Request(alias, declarations[0].request.requirement), 'index')
            shared = project_cache_claims(p, p.id, [declarations[-1], denied], scopes=('ram',),
                                          scope='ram', partitions=('index',))
            self.assertEqual(len(shared.leaves), 17)
            for key, leaf in shared.leaves.items():
                self.assertEqual(selected.leaves[key].owner, 'index')
                self.assertTrue(leaf.permission_conflict)
                self.assertIsNone(leaf.owner)
            block = identify(p, 'file', at=pins[0].generation, expected=pins[0].revision, path=(1, 0))
            self.assertEqual(block.digest, tail)
            binding = Binding('a', 'v1', ('zone',), 'binding', 'test', 1, 10)
            obs = Observation(block, 'a', 'v1', 'slot', 'durable', 'verified', 'obs', 'test', 1, 10, None)
            for i, decl in enumerate(declarations):
                args = dict(scopes=('ram',), bindings=(binding,), observations=(obs,), now=2, losses=0)
                if i == 0:
                    check = assess_resource(p, p.id, decl.request, **args)
                    self.assertEqual(check['blocks'][tail]['evidence'], 'observed')
                    self.assertEqual(check['recovery'], 'unproven')
                else:
                    with self.assertRaisesRegex(ValueError, 'wrong block or point'):
                        assess_resource(p, p.id, decl.request, **args)
            p.verify(expected=p.head)
