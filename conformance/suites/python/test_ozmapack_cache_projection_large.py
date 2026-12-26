# SPDX-License-Identifier: MIT
"""Explicit inventory and claim budgets; no cache admission or reads."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from ozma_sdk import ozmapack_cache_projection as cache
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_requirements import Request, Requirement, project
from test_ozmapack_layouts import MemoryPack


def declare(pin, source, partition='hot', decision='allow'):
    rule = Requirement(source, (), (('ram', decision),)) if source else None
    return cache.Declaration(Request(pin, rule), partition)


class LargeCache(unittest.TestCase):
    def setUp(self):
        self.p = MemoryPack()
        self.addCleanup(self.p.close)
        self.options = dict(scopes=('ram',), scope='ram', partitions=('hot', 'cold'))
        self.limits = dict(max_blocks=32768, max_edges=262144, max_memberships=262144, max_claims=65536)

    def large(self, items, **changes):
        return cache.project_cache_claims_large(self.p, self.p.id, items,
                                                **(self.options | self.limits | changes))

    def test_large_exact_and_overflow_before_expansion(self):
        # A real, verified v1 tree with 8192 distinct four-byte leaves.
        p = self.p
        with p.workspace(expected=p.head) as w:
            nodes = [w._store(i.to_bytes(4, 'big')) for i in range(8192)]
            for _ in range(3):
                nodes = [w._store(None, nodes[i:i+64]) for i in range(0, len(nodes), 64)]
            rev = w._revision('tree', 'native', 'bytes', '{}', (*nodes[0], 3))
            alias = w.put('first', bytes(4))
        p.verify(expected=p.head)
        p.db.execute('PRAGMA query_only=ON')
        pin = Pin(p.head, 'tree', 'native', rev)
        extra = Pin(p.head, 'first', 'native', alias)
        items = [declare(pin, str(i), 'cold' if i == 7 else 'hot') for i in range(8)]
        with self.assertRaisesRegex(ValueError, 'dependency block limit'):
            cache.project_cache_claims(p, p.id, items[:1], **self.options)
        with self.assertRaisesRegex(ValueError, 'dependency block limit'):
            project(p, p.id, [items[0].request], scopes=('ram',))
        exact = dict(max_blocks=8323, max_edges=8322, max_memberships=66584, max_claims=65536)
        with patch.object(cache, '_selection', side_effect=AssertionError('standard walk')):
            single = self.large(items[:1], max_blocks=8323, max_edges=8322,
                                max_memberships=8323, max_claims=8192)
            self.assertEqual(len(single.claims), 8192)
            self.assertTrue(all(owner == 'hot' for _, owner in single.claims))
            result = self.large(items, **exact)
        self.assertEqual(len(result.leaves), 8192)
        self.assertEqual(len(result.claims), 65536)
        self.assertTrue(all(v.partition_conflict and v.references == tuple(range(8))
                            for v in result.leaves.values()))
        self.assertTrue(all(owner is None for _, owner in result.claims))
        self.assertEqual(result.authority, 'none')
        with patch.object(cache, '_summarize', side_effect=AssertionError('expanded')), \
                patch.object(cache, 'LeafClaims', side_effect=AssertionError('partial leaf')), \
                patch.object(cache, 'CacheProjection', side_effect=AssertionError('partial report')):
            for name, value in exact.items():
                error = 'cache claim limit' if name == 'max_claims' else 'dependency .* limit'
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, error):
                    self.large(items, **(exact | {name: value-1}))
            # One additional shared owner, no additional blocks, 65537 claims.
            with self.assertRaisesRegex(ValueError, 'cache claim limit'):
                self.large(items + [declare(extra, None, None)])

    def test_equivalence_and_duplicate_bypasses(self):
        p = self.p
        with p.workspace(expected=p.head) as w:
            rev = w.put('a', b'x' * 8192, layout='paged')
        old = Pin(p.head, 'a', 'native', rev)
        with p.workspace(expected=p.head) as w:
            new = w.patch('a', 0, b'y', expected=rev)
        current = replace(old, generation=p.head, revision=new)
        missing = declare(old, None, None)
        for items in ([declare(old, 'a'), declare(current, 'b')],
                      [declare(old, 'a'), declare(current, 'b', 'cold')],
                      [declare(old, 'a'), declare(current, 'b', decision='deny')],
                      [declare(old, 'a', 'absent'), declare(current, 'b')],
                      [missing, missing, declare(current, 'c')]):
            for scope in ('ram', 'unknown'):
                expected = cache.project_cache_claims(p, p.id, items, **(self.options | dict(scope=scope)))
                cost = len(items) + 1  # repeated child counted once per owner
                self.assertEqual(len(expected.claims), cost)
                self.assertEqual(self.large(items, scope=scope, max_claims=cost), expected)
                with self.assertRaisesRegex(ValueError, 'cache claim limit'):
                    self.large(items, scope=scope, max_claims=cost-1)

    def test_required_limits_and_validation(self):
        p = self.p
        with p.workspace(expected=p.head) as w:
            rev = w.put('a', b'')
        pin = Pin(p.head, 'a', 'native', rev)
        item = declare(pin, 'a')
        with patch.object(p, 'block', side_effect=AssertionError('unexpected read')):
            for name, cap in self.limits.items():
                limits = self.limits.copy()
                del limits[name]
                with self.assertRaises(TypeError):
                    cache.project_cache_claims_large(p, p.id, [item], **self.options, **limits)
                for invalid in (True, -1, cap+1, None):
                    with self.assertRaises(ValueError):
                        self.large([item], **{name: invalid})
            for items in ([], [item, item], [declare(pin, None)]*129, [declare(pin, 'b', decision='bad')],
                          [replace(item, request=None)], [declare(replace(pin, revision='0'*64), 'c')]):
                with self.assertRaises(ValueError):
                    self.large(items)
            with self.assertRaisesRegex(ValueError, 'wrong package'):
                cache.project_cache_claims_large(p, 'other', [item], **self.options, **self.limits)
        with self.assertRaisesRegex(ValueError, 'cache claim limit'):
            self.large([item], max_claims=0)
