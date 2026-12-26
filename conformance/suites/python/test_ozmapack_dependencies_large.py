# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK, _leaf
from ozma_sdk.ozmapack_dependencies import Pin, dependencies, dependencies_large
from ozma_sdk.ozmapack_layout import check_layout_large
from test_ozmapack_layouts import MemoryPack


CAP = dict(max_blocks=32768, max_edges=262144, max_memberships=262144)


class LargeDependencies(unittest.TestCase):
    def test_history_duplicates_and_shared_slots(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp) / 'history'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        rev = w.put('x', b'a' * CHUNK, layout='grouped', rep='raw')
                        leaf = w.put('y', b'a' * 16384)
                    old = Pin(p.head, 'x', 'raw', rev)
                    other = Pin(p.head, 'y', 'native', leaf)
                    with p.workspace(expected=p.head) as w:
                        rev = w.patch('x', 0, b'b', rep='raw', expected=old.revision)
                    new = replace(old, generation=p.head, revision=rev)
                with Package.open(path) as p:
                    pins = [old, new, old, other]
                    expected = dependencies(p, pins)
                    limits = dict(max_blocks=6, max_edges=10, max_memberships=11)
                    with patch.object(p, 'block', wraps=p.block) as reads:
                        inv = dependencies_large(p, p.id, pins, **limits)
                    self.assertEqual(inv, expected)
                    self.assertEqual(reads.call_count, 6)
                    self.assertEqual(inv.blocks[inv.roots[3]].references, (0, 1, 2, 3))
                    self.assertEqual(inv.blocks[inv.roots[0]].references, (0, 2))
                    group = inv.blocks[inv.roots[0]].children[0]
                    self.assertEqual(inv.blocks[group].children, (inv.roots[3],) * 4)
                    for key, value in limits.items():
                        with self.assertRaisesRegex(ValueError, 'dependency .* limit'):
                            dependencies_large(p, p.id, pins, **(limits | {key: value-1}))

    def test_reject_before_reads(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'')
            pin = Pin(p.head, 'x', 'native', rev)
            with patch.object(p, 'block', side_effect=AssertionError('unexpected fetch')):
                with self.assertRaises(TypeError):
                    dependencies_large(p, p.id, [pin], max_blocks=1, max_edges=0)
                with self.assertRaisesRegex(ValueError, 'wrong package'):
                    dependencies_large(p, 'other', [pin], **CAP)
                for pins in ([], [pin]*129, [pin, replace(pin, revision='0'*64)]):
                    with self.assertRaises(ValueError):
                        dependencies_large(p, p.id, pins, **CAP)
                for key, value in CAP.items():
                    for bad in (False, 1.0, -1, value+1):
                        with self.assertRaisesRegex(ValueError, 'invalid dependency limit'):
                            dependencies_large(p, p.id, [pin], **(CAP | {key: bad}))
                    with self.assertRaisesRegex(ValueError, 'invalid dependency limit'):
                        dependencies(p, [pin], **{key: value})
                with patch.object(p, 'blocks', lambda key: b''):
                    with self.assertRaisesRegex(ValueError, 'committed local'):
                        dependencies_large(p, p.id, [pin], **CAP)
                with self.assertRaisesRegex(ValueError, 'committed local'), p.workspace(expected=p.head):
                    dependencies_large(p, p.id, [pin], **CAP)
            inv = dependencies_large(p, p.id, [pin]*128, max_blocks=1, max_edges=0, max_memberships=128)
            self.assertEqual(inv.blocks[inv.roots[0]].references, tuple(range(128)))

    def test_leaf_integrity_is_separate_from_geometry(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'short', layout='grouped')
            pin = Pin(p.head, 'x', 'native', rev)
            p.db.execute('UPDATE blocks SET data=? WHERE hash=?', (b'wrong', _leaf(b'short')))
            info = check_layout_large(p, p.id, pin, max_nodes=3, max_edges=2)
            self.assertEqual(info.compatible, ('grouped',))
            with self.assertRaisesRegex(ValueError, 'corrupt block'):
                dependencies_large(p, p.id, [pin], **CAP)

    def test_edges_above_original_cap(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                leaves = [w._store(c) for c in (b'a', b'b')]
                groups = [w._store(None, [leaves[(i >> bit) & 1] for bit in range(64)])
                          for i in range(1024)]
                parents = [w._store(None, groups[i:i+64]) for i in range(0, 1024, 64)]
                root = w._store(None, parents)
                rev = w._revision('x', 'native', 'bytes', '{}', (*root, 3))
            pins = [Pin(p.head, 'x', 'native', rev)]
            with self.assertRaisesRegex(ValueError, 'dependency edge limit'):
                dependencies(p, pins)
            inv = dependencies_large(p, p.id, pins, max_blocks=1043, max_edges=66576, max_memberships=1043)
            self.assertEqual(sum(len(b.children) for b in inv.blocks.values()), 66576)
            self.assertEqual(len(inv.blocks), 1043)
