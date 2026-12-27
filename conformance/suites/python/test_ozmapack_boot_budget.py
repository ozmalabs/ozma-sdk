# SPDX-License-Identifier: MIT
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_boot as boot
from ozma_sdk.ozmapack import Resource


class BootBudget(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def refused(self, p, names, limit, message='logical byte budget exceeded', **opts):
        dest = self.root / 'refused'
        with ExitStack() as stack:
            for obj, attr in ((p, '_block'), (Resource, 'open'), (Resource, 'read'),
                              (boot.tempfile, 'TemporaryDirectory'), (Path, 'open')):
                stack.enter_context(patch.object(obj, attr, side_effect=AssertionError(attr)))
            with self.assertRaisesRegex(ValueError, message):
                boot.export(p, dest, names, max_logical_bytes=limit, **opts)
        self.assertFalse(dest.exists())

    def test_selected_sizes_and_identical_output(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), Package.create(
                self.root / str(alignment), alignment=alignment
            ) as p:
                with p.workspace(expected=p.head) as w:
                    w.put('a', b'x' * 8192, layout='paged')
                    w.put('b', b'x' * 8192, layout='paged')
                    w.put('ignored', b'other')
                self.assertEqual(p.resolve('a').root, p.resolve('b').root)
                self.refused(p, ['b', 'a'], 16383)
                plain = self.root / f'plain-{alignment}'
                exact = self.root / f'exact-{alignment}'
                pin = boot.export(p, plain, ['a', 'b'])
                self.assertEqual(boot.export(p, exact, iter(['b', 'a']), max_logical_bytes=16384), pin)
                self.assertEqual(exact.read_bytes(), plain.read_bytes())

    def test_zero_and_selection_validation(self):
        with Package.create(self.root / 'p') as p:
            with p.workspace(expected=p.head) as w:
                w.put('empty', b'')
                w.put('one', b'1')
            boot.export(p, self.root / 'zero', ['empty'], max_logical_bytes=0)
            self.refused(p, ['empty', 'one'], 0)
            for bad in (-1, True, False, 1.0, '1'):
                self.refused(p, ['one'], bad, 'max_logical_bytes')
            for names in ([], ['one', 'one'], [str(i) for i in range(65537)]):
                self.refused(p, names, 2, 'invalid boot selection')
            self.refused(p, ['one', 'z' * 128], 2, 'boot key exceeds slot')

    def test_changed_revision_after_preflight(self):
        with Package.create(self.root / 'p') as p:
            with p.workspace(expected=p.head) as w:
                w.put('a', b'a')
            before = p.resolve('a')
            with p.workspace(expected=p.head) as w:
                w.put('a', b'longer')
            after = p.resolve('a')
            dest = self.root / 'changed'
            with patch.object(p, 'resolve', side_effect=[before, after]), \
                    patch.object(Resource, 'open', side_effect=AssertionError('payload read')):
                with self.assertRaisesRegex(ValueError, 'boot selection changed'):
                    boot.export(p, dest, ['a'], max_logical_bytes=1)
            self.assertFalse(dest.exists())

    def test_sparse_shrink_only_charges_selected_point(self):
        with Package.create(self.root / 'p') as p:
            with p.workspace(expected=p.head) as w:
                w.put('a', b'a')
                w.put('z', b'', layout='grouped')
            limits = dict(max_nodes=4096, max_edges=32768)
            huge = (1 << 40) + 1
            with p.workspace(expected=p.head) as w:
                w.grouped_truncate('z', huge, expected=p.resolve('z').revision, **limits)
            old = p.head
            self.refused(p, ['a', 'z'], huge)
            with p.workspace(expected=p.head) as w:
                w.grouped_truncate('z', 7, expected=p.resolve('z').revision, **limits)
            self.refused(p, ['a', 'z'], huge, at=old)
            self.refused(p, ['a', 'z'], 7)
            boot.export(p, self.root / 'small', ['a', 'z'], max_logical_bytes=8)
            boot.export(p, self.root / 'only-a', ['a'], at=old, max_logical_bytes=1)
