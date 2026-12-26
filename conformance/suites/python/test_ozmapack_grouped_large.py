# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_layout as layouts
from ozma_sdk.ozmapack import CHUNK, GROUP_LEAF, Workspace
from ozma_sdk.ozmapack_dependencies import Pin
from test_ozmapack_layouts import MemoryPack


CAP = dict(max_nodes=32768, max_edges=262144)


def seed(p, data=b'abc', layout='grouped'):
    with p.workspace(expected=p.head) as w:
        rev = w.put('log', data, rep='raw', layout=layout)
    return Pin(p.head, 'log', 'raw', rev)


def grow(p, pin, **limits):
    return layouts.checked_append_grouped_large(p, p.id, pin, b'!', **limits)


class GroupedLarge(unittest.TestCase):
    def test_explicit_caps_and_scope(self):
        with MemoryPack() as p:
            pin = seed(p, b'')
            report = layouts.check_layout_large(p, p.id, pin, **CAP)
            with self.assertRaises(TypeError):
                grow(p, pin, max_nodes=10)
            with self.assertRaises(TypeError):
                grow(p, pin, **CAP, checked=report)
            with self.assertRaisesRegex(ValueError, 'invalid pin'):
                grow(p, report, **CAP)
            for limits in (dict(max_nodes=32769), dict(max_edges=262145), dict(max_edges=-1),
                           dict(max_nodes=True), dict(max_edges=1.0)):
                with self.assertRaisesRegex(ValueError, 'invalid layout limit'):
                    grow(p, pin, **(CAP | limits))
            with self.assertRaisesRegex(ValueError, 'invalid layout limit'):
                layouts.checked_append(p, p.id, pin, b'!', layout='grouped', **CAP)
            with self.assertRaisesRegex(ValueError, 'invalid layout limit'):
                layouts.check_layout(p, p.id, pin, **CAP)
            after = grow(p, pin, max_nodes=1, max_edges=0)
            self.assertEqual(layouts.check_layout(p, p.id, after).compatible, ('grouped',))
            with self.assertRaisesRegex(ValueError, 'stale generation'):
                grow(p, pin, **CAP)
            for layout in ('stream', 'paged'):
                other = seed(p, layout=layout)
                with self.assertRaisesRegex(ValueError, 'append layout'):
                    grow(p, other, **CAP)

    def test_mixed_interior_and_wrong_identity_before_workspace(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                bad = w._page_group(b'x' * CHUNK)
                good = w._page_group(b'y' * CHUNK, GROUP_LEAF)
                tail = w._page_group(b'z' * 33, GROUP_LEAF)
                root = w._store(None, [w._store(None, [bad, good, tail])])
                rev = w._revision('log', 'raw', 'bytes', '{}', (*root, 3))
            pin = Pin(p.head, 'log', 'raw', rev)
            p.verify(expected=pin.generation)
            self.assertEqual(layouts.check_layout_large(p, p.id, pin, **CAP).compatible, ())
            with patch.object(p, 'workspace', side_effect=AssertionError('early workspace')):
                with self.assertRaisesRegex(ValueError, 'append layout'):
                    grow(p, pin, **CAP)
                with self.assertRaisesRegex(ValueError, 'revision mismatch'):
                    grow(p, replace(pin, revision='0'*64), **CAP)
                with self.assertRaisesRegex(ValueError, 'wrong package'):
                    layouts.checked_append_grouped_large(p, 'other', pin, b'!', **CAP)

    def test_race_and_rollback(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp) / 'catalog'
                with Package.create(path, alignment=alignment) as p:
                    pin = seed(p)
                    with patch.object(Workspace, '_publish', side_effect=RuntimeError('abort')):
                        with self.assertRaisesRegex(RuntimeError, 'abort'):
                            grow(p, pin, **CAP)
                    p.verify(expected=pin.generation)
                    original = layouts.check_layout_large

                    def race(*args, **kwargs):
                        info = original(*args, **kwargs)
                        with Package.open(path, writable=True) as other:
                            with other.workspace(expected=pin.generation) as w:
                                w.put('unrelated', b'new')
                        return info

                    with patch.object(layouts, 'check_layout_large', race), patch.object(
                            Workspace, '_append_tail', side_effect=AssertionError('stale mutation')):
                        with self.assertRaisesRegex(ValueError, 'stale volume|stale generation'):
                            grow(p, pin, **CAP)
                with Package.open(path) as p:
                    self.assertEqual(p.resolve('log', 'raw').revision, pin.revision)
                    p.verify()

    def test_distinct_slots_above_default_edge_cap(self):
        # Two regions, 1024 distinct 64-child parents. Only two leaf payloads.
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                regions = [w._page_group(c * CHUNK, GROUP_LEAF) for c in (b'a', b'b')]
                parents = [w._store(None, [regions[(i >> bit) & 1] for bit in range(64)])
                           for i in range(1024)]
                upper = [w._store(None, parents[i:i+64]) for i in range(0, 1024, 64)]
                root = w._store(None, [w._store(None, upper)])
                rev = w._revision('log', 'raw', 'bytes', '{}', (*root, 5))
            pin = Pin(p.head, 'log', 'raw', rev)
            with self.assertRaisesRegex(ValueError, 'layout edge limit'):
                layouts.check_layout(p, p.id, pin)
            info = layouts.check_layout_large(p, p.id, pin, **CAP)
            self.assertEqual((info.nodes, info.edges), (1046, 66585))
            with patch.object(p, 'workspace', side_effect=AssertionError('early workspace')):
                with self.assertRaisesRegex(ValueError, 'layout edge limit'):
                    grow(p, pin, max_nodes=1046, max_edges=66584)
            after = grow(p, pin, max_nodes=1046, max_edges=66585)
            self.assertEqual(p.resolve('log', 'raw').read((1 << 32)-1, 2), b'a!')
            p.verify(expected=after.generation)
