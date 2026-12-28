# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk import ozmapack_layout as layouts
from ozma_sdk.ozmapack import CHUNK, PAGE, Workspace
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import check_layout, checked_append
from test_ozmapack_layouts import MemoryPack


def seed(p, data=b'abc', layout='paged'):
    with p.workspace(expected=p.head) as w:
        revision = w.put('item', data, layout=layout, rep='raw', metadata={'tag': 'keep'})
        w.put('item', b'native')
        w.put('other', data, rep='raw')
    return Pin(p.head, 'item', 'raw', revision)


class CheckedAppend(unittest.TestCase):
    def test_owned_workspace_file_limit(self):
        for mode in ('stream', 'paged', 'grouped', 'large'):
            with self.subTest(mode=mode), TemporaryDirectory() as tmp:
                path, trial = Path(tmp)/'pack', Path(tmp)/'trial'
                layout = 'grouped' if mode == 'large' else mode
                with Package.create(path, alignment=4096) as p:
                    first = seed(p, layout=layout)

                def append(p, limit):
                    if mode == 'large':
                        return layouts.checked_append_grouped_large(
                            p, p.id, first, b'd', max_nodes=32, max_edges=32, max_file_bytes=limit)
                    return checked_append(p, p.id, first, b'd', layout=layout, max_file_bytes=limit)

                trial.write_bytes(path.read_bytes())
                with Package.open(trial, writable=True) as p:
                    expected = append(p, None)
                end = trial.stat().st_size
                with Package.open(path, writable=True) as p:
                    with self.assertRaisesRegex(ValueError, '^file byte limit$'):
                        append(p, end - 1)
                    self.assertFalse(p.writable)
                    self.assertLess(path.stat().st_size, end)
                with Package.open(path, writable=True) as p:
                    p.verify(expected=first.generation)
                    self.assertEqual(append(p, end), expected)
                    self.assertEqual(path.stat().st_size, end)
                    self.assertEqual(p.resolve('item', 'raw').read(0, 4), b'abcd')
                    p.verify(expected=expected.generation)

    def test_empty_and_reopen(self):
        for alignment in (None, 4096):
            for layout in ('stream', 'paged'):
                with self.subTest(alignment=alignment, layout=layout), TemporaryDirectory() as tmp:
                    path = Path(tmp)/'pack'
                    with Package.create(path, package_id='fixture', alignment=alignment) as p:
                        first = seed(p, b'')
                        middle = checked_append(p, 'fixture', first, b'a' * CHUNK, layout=layout)
                        last = checked_append(p, 'fixture', middle, b'end', layout=layout, evidence={'id': 1})
                        self.assertEqual(last.generation, p.head)
                        self.assertEqual(check_layout(p, 'fixture', last).compatible, (layout,))
                    with Package.open(path) as p:
                        self.assertEqual(next(p.history('item', 'raw'))['evidence'], {'id': 1})
                        p.verify(expected=last.generation)
                        for pin, data in ((first, b''), (middle, b'a'*CHUNK), (last, b'a'*CHUNK+b'end')):
                            item = p.resolve(pin.resource, pin.representation, at=pin.generation)
                            self.assertEqual(item.revision, pin.revision)
                            self.assertEqual(item.metadata, {'tag': 'keep'})
                            self.assertEqual(item.read(0, CHUNK+4), data)
                        self.assertEqual(p.resolve('item').read(0, 6), b'native')
                        with self.assertRaisesRegex(ValueError, 'idle writable'):
                            checked_append(p, 'fixture', last, b'!', layout=layout)

    def test_noncanonical_short_tail_refused_before_workspace(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'pack'
                with Package.create(path, package_id='fixture', alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        first = w._store(None, [w._store(b'a'*16384)]*4)
                        full = w._store(None, [w._store(b'b'*PAGE)]*16)
                        tail = w._store(None, [w._store(b'c'*33)])
                        root = w._store(None, [first, full, tail])
                        rev = w._revision('item', 'raw', 'bytes', '{}', (*root, 2))
                    pin = Pin(p.head, 'item', 'raw', rev)
                    before = path.read_bytes(), p.db.total_changes
                    with patch.object(p, 'workspace', side_effect=AssertionError('entered workspace')):
                        with self.assertRaisesRegex(ValueError, 'does not match append layout'):
                            checked_append(p, 'fixture', pin, b'!'*5000, layout='paged')
                    self.assertEqual((path.read_bytes(), p.db.total_changes), before)
                    self.assertEqual(p.head, pin.generation)
                    # Existing right-edge-only behavior is unchanged.
                    with p.workspace(expected=p.head) as w:
                        w.append('item', b'!'*5000, rep='raw', expected=rev, layout='paged')
                    p.verify(expected=p.head)

    def test_stale_head_between_check_and_append(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'pack'
                with Package.create(path, package_id='fixture', alignment=alignment) as p:
                    pin = seed(p)
                    def race(*args, **kwargs):
                        checked = check_layout(*args, **kwargs)
                        with Package.open(path, writable=True) as other:
                            with other.workspace(expected=pin.generation) as w:
                                w.put('unrelated', b'new head')
                        return checked
                    with patch.object(layouts, 'check_layout', side_effect=race), \
                            patch.object(Workspace, 'append', side_effect=AssertionError('stale append')):
                        with self.assertRaisesRegex(ValueError, 'stale volume|stale generation'):
                            checked_append(p, 'fixture', pin, b'!', layout='paged')
                with Package.open(path, writable=True) as p:
                    self.assertNotEqual(p.head, pin.generation)
                    self.assertEqual(p.resolve('item', 'raw').revision, pin.revision)
                    with self.assertRaisesRegex(ValueError, 'stale generation'):
                        checked_append(p, 'fixture', pin, b'!', layout='paged')
                    self.assertEqual(p.verify()['changes'], 4)

    def test_reject_wrong_scope_and_preserve_caller_batch(self):
        with MemoryPack() as p:
            pin = seed(p)
            check = check_layout(p, p.id, pin)
            for bad in (check, replace(pin, resource='other'), replace(pin, representation='native'),
                        replace(pin, revision='0'*64), replace(pin, generation=None)):
                with self.assertRaises(ValueError):
                    checked_append(p, p.id, bad, b'x', layout='paged')
            with self.assertRaisesRegex(ValueError, 'wrong package'):
                checked_append(p, 'other', pin, b'x', layout='paged')
            for mode, data in [('stream', b'x'), ('mid', b'x'), ('paged', b''), ('paged', bytearray(b'x'))]:
                with self.assertRaises(ValueError):
                    checked_append(p, p.id, pin, data, layout=mode)
            with p.workspace(expected=pin.generation) as w:
                w.put('before', b'yes')
                with self.assertRaisesRegex(ValueError, 'idle writable'):
                    checked_append(p, p.id, pin, b'x', layout='paged')
                w.put('after', b'yes')
            self.assertEqual(p.verify()['changes'], 5)
            self.assertEqual(p.resolve('item','raw').revision, pin.revision)

    def test_rollback_after_staging_then_retry(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'pack'
                with Package.create(path, package_id='fixture', alignment=alignment) as p:
                    pin = seed(p)
                    prior = p.verify()
                    publish = Workspace._publish
                    def interrupt(w):
                        publish(w)
                        self.assertNotEqual(w.pack.head, pin.generation)
                        raise RuntimeError('interrupted before commit')
                    with patch.object(Workspace, '_publish', interrupt):
                        with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                            checked_append(p, 'fixture', pin, b'bad', layout='paged')
                    self.assertEqual(p.verify(), prior)
                with Package.open(path, writable=True) as p:
                    self.assertEqual(p.verify(), prior)
                    last = checked_append(p, 'fixture', pin, b'good', layout='paged')
                    self.assertEqual(p.resolve('item','raw').read(0, 10), b'abcgood')
                    p.verify(expected=last.generation)

    def test_sparse_limits_and_no_report_reuse(self):
        with MemoryPack() as p:
            pin = seed(p, b'')
            with p.workspace(expected=p.head) as w:
                rev = w.truncate('item', 1 << 40, layout='paged', rep='raw', expected=pin.revision)
            pin = replace(pin, generation=p.head, revision=rev)
            with patch.object(layouts, 'check_layout', wraps=check_layout) as checks:
                for opts in (dict(max_nodes=5), dict(max_edges=271), dict(max_edges=False)):
                    with self.assertRaises(ValueError):
                        checked_append(p, p.id, pin, b'!', layout='paged', **opts)
                    self.assertEqual(p.head, pin.generation)
                with patch.object(p, 'block', wraps=p.block) as reads:
                    after = checked_append(p, p.id, pin, b'!', layout='paged', max_nodes=6, max_edges=272)
                self.assertEqual(reads.call_count, 5)
                self.assertEqual(checks.call_count, 4)
            self.assertEqual(p.resolve('item', 'raw').read((1<<40)-1, 2), b'\0!')
            self.assertEqual(p.resolve('item', 'raw', at=pin.generation).size, 1 << 40)
            self.assertEqual(check_layout(p, p.id, after).compatible, ('paged',))
            p.verify(expected=after.generation)

    def test_compact_max_file_bytes_requires_aligned_before_workspace(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'pack'
            with Package.create(path, alignment=None) as p:
                pin = seed(p)
                before = path.read_bytes(), p.head, p.resolve('item', 'raw').revision
                with patch.object(p, 'workspace', side_effect=AssertionError('entered workspace')):
                    with self.assertRaisesRegex(ValueError, 'requires aligned'):
                        checked_append(p, p.id, pin, b'd', layout='paged', max_file_bytes=1 << 30)
                self.assertEqual((path.read_bytes(), p.head, p.resolve('item', 'raw').revision), before)
                last = checked_append(p, p.id, pin, b'd', layout='paged')
                self.assertEqual(last.generation, p.head)
                self.assertEqual(p.resolve('item', 'raw').read(0, 4), b'abcd')
                p.verify(expected=last.generation)
