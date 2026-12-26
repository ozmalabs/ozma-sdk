# SPDX-License-Identifier: MIT
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ozma_sdk.ozmapack import CHUNK, FANOUT, PAGE
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import check_layout
from test_ozmapack_layouts import MemoryPack


class LayoutCheckTests(unittest.TestCase):
    def setUp(self):
        self.p = MemoryPack()
        self.addCleanup(self.p.close)

    def put(self, data, layout='paged', kind='bytes'):
        with self.p.workspace(expected=self.p.head) as w:
            revision = w.put('asset', data, layout=layout, kind=kind, rep='raw')
        return Pin(self.p.head, 'asset', 'raw', revision)

    def check(self, pin, **opts):
        return check_layout(self.p, self.p.id, pin, **opts)

    def test_boundaries_and_retired_history(self):
        cases = []
        edge = CHUNK * FANOUT
        for layout in ('paged', 'stream'):
            for n in (0, 1, PAGE, PAGE + 1, CHUNK - 1, CHUNK, CHUNK + 1, edge - 1, edge, edge + 1):
                cases.append((self.put(b'x' * n, layout), n, layout))
        with self.p.workspace(expected=self.p.head) as w:
            w.retire('asset', rep='raw')
        self.p.db.execute('PRAGMA query_only=ON')
        for pin, n, layout in cases:
            result = self.check(pin)
            self.assertEqual(result.pin, pin)
            self.assertEqual(result.logical_bytes, n)
            self.assertEqual(result.compatible, (layout,) if n else ('stream', 'paged', 'grouped'))
            if n <= PAGE:
                self.assertEqual(result.height, int(n > 0 and layout == 'paged'))

    def test_one_tib_distinct_dag_limits(self):
        first = self.put(b'')
        with self.p.workspace(expected=self.p.head) as w:
            rev = w.truncate('asset', 1 << 40, layout='paged', expected=first.revision, rep='raw')
        pin = replace(first, revision=rev, generation=self.p.head)
        with patch.object(self.p, 'block', wraps=self.p.block) as loads:
            result = self.check(pin, max_nodes=6, max_edges=272)
        self.assertEqual(result.compatible, ('paged',))
        self.assertEqual((result.nodes, result.branches, result.edges), (6, 5, 272))
        self.assertEqual(loads.call_count, 5)
        self.assertEqual(len({c.args[0] for c in loads.call_args_list}), 5)
        for opts in (dict(max_nodes=5), dict(max_edges=271), dict(max_nodes=True),
                     dict(max_edges=65537), dict(max_nodes=8193), dict(max_edges=-1)):
            with self.assertRaises(ValueError):
                self.check(pin, **opts)

    def test_noncanonical_earlier_group_short_tail(self):
        # Test fixture only: construct an otherwise valid v1 branch with four
        # 16 KiB leaves, followed by a normal complete group and a short tail.
        with self.p.workspace(expected=self.p.head) as w:
            earlier = w._store(None, [w._store(b'a' * 16384)] * 4)
            normal = w._store(None, [w._store(b'b' * PAGE)] * 16)
            tail = w._store(None, [w._store(b'c' * 33)])
            root = w._store(None, [earlier, normal, tail])
            rev = w._revision('asset', 'raw', 'bytes', '{}', (*root, 2))
        pin = Pin(self.p.head, 'asset', 'raw', rev)
        self.p.verify(expected=pin.generation)
        result = self.check(pin)
        self.assertEqual(result.compatible, ())
        self.assertEqual(result.branches, 4)
        with self.p.workspace(expected=pin.generation) as w:
            after = w.append('asset', b'!' * 5000, layout='paged', rep='raw', expected=rev)
        self.assertEqual(self.check(replace(pin, generation=self.p.head, revision=after)).compatible, ())
        self.p.verify(expected=self.p.head)

    def test_invalid_intermediate_packing(self):
        # Each page group is individually valid but a short non-final region
        # followed by a full region violates canonical upper-level packing.
        with self.p.workspace(expected=self.p.head) as w:
            page = w._store(b'a' * PAGE)
            groups = [w._store(None, [page] * n) for n in (1, 16)]
            root = w._store(None, groups)
            rev = w._revision('asset', 'raw', 'bytes', '{}', (*root, 2))
        self.p.verify()
        self.assertEqual(self.check(Pin(self.p.head, 'asset', 'raw', rev)).compatible, ())

    def test_missing_leaf_is_not_checked_but_corrupt_branch_fails(self):
        pin = self.put(b'a' * PAGE)
        result = self.check(pin)
        self.p.db.execute('DELETE FROM blocks WHERE hash<>?', (result.root,))
        self.assertEqual(self.check(pin), result)
        with self.assertRaises(ValueError):
            self.p.verify(expected=pin.generation)
        self.p.db.execute("UPDATE blocks SET data=x'00'")
        with self.assertRaises(ValueError):
            self.check(pin)

    def test_inconsistent_repeated_digest(self):
        with self.p.workspace(expected=self.p.head) as w:
            leaf = w._store(b'a' * PAGE)
            root = w._store(None, [leaf, (leaf[0], 1)])
            rev = w._revision('asset', 'raw', 'bytes', '{}', (*root, 1))
        with self.assertRaisesRegex(ValueError, 'inconsistent block shape'):
            self.check(Pin(self.p.head, 'asset', 'raw', rev))

    def test_scope_limits_and_no_providers(self):
        pin = self.put(b'short', 'stream')
        with patch.object(self.p, 'block', side_effect=AssertionError('leaf read')):
            self.assertEqual(self.check(pin, max_nodes=1, max_edges=0).nodes, 1)
        with self.assertRaises(ValueError):
            self.check(pin, max_nodes=0)
        with self.assertRaises(ValueError):
            check_layout(self.p, 'other', pin)
        for bad in (replace(pin, revision='0'*64), replace(pin, generation=None), replace(pin, resource='')):
            with self.assertRaises(ValueError):
                self.check(bad)
        with self.assertRaisesRegex(ValueError, 'committed local'), self.p.workspace(expected=self.p.head):
            self.check(pin)
        with patch.object(self.p, 'blocks', lambda key: self.fail('external access')):
            with self.assertRaisesRegex(ValueError, 'committed local'):
                self.check(pin)
        with patch.object(self.p, 'volume', SimpleNamespace(provider=object())):
            with self.assertRaisesRegex(ValueError, 'committed local'):
                self.check(pin)
        special = self.put(b'abc', kind='custom')
        with self.assertRaisesRegex(ValueError, 'plain bytes'):
            self.check(special)
