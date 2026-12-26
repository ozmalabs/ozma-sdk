# SPDX-License-Identifier: MIT
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_layout as layouts
from ozma_sdk.ozmapack import CHUNK, Workspace
from ozma_sdk.ozmapack_dependencies import Pin
from test_ozmapack_layouts import MemoryPack


def seed(p):
    with p.workspace(expected=p.head) as w:
        rev = w.put('item', b'a' * CHUNK + b'b' * CHUNK + b'end', rep='raw', layout='grouped')
    return Pin(p.head, 'item', 'raw', rev)


def extend(p, pin, **limits):
    return layouts.checked_append(p, p.id, pin, b'!', layout='grouped', **limits)


class GroupedScale(unittest.TestCase):
    def test_exact_budgets_and_fresh_scans(self):
        with MemoryPack() as p:
            pin = seed(p)
            info = layouts.check_layout(p, p.id, pin)
            with patch.object(p, 'workspace', side_effect=AssertionError('early workspace')):
                for limits in (dict(max_nodes=info.nodes-1), dict(max_edges=info.edges-1),
                               dict(max_nodes=8193), dict(max_edges=65537)):
                    with self.assertRaisesRegex(ValueError, 'limit'):
                        extend(p, pin, **limits)
            scans = []
            inspect = layouts._inspect_tree

            def observe(*args):
                scans.append(p.db.in_transaction)
                return inspect(*args)

            with patch.object(layouts, '_inspect_tree', observe):
                new = extend(p, pin, max_nodes=info.nodes, max_edges=info.edges)
                last = extend(p, new)
                with p.workspace(expected=last.generation) as w:
                    w.append('item', b'!', layout='grouped', rep='raw', expected=last.revision)
            self.assertEqual(scans, [False, False, True])
            self.assertEqual(p.resolve('item', 'raw').read(2 * CHUNK, 8), b'end!!!')
            with self.assertRaises(TypeError):
                extend(p, pin, checked=info)
            p.verify()

    def test_locked_identity_and_locality(self):
        for field, replacement in [('resource_id', 'other'), ('representation_id', 'native'),
                                   ('revision', '0'*64), ('root', '0'*64), ('size', 0),
                                   ('height', 0), ('kind', 'other')]:
            with self.subTest(field=field), MemoryPack() as p:
                pin = seed(p)
                resolve = p.resolve

                def changed(*args, **kwargs):
                    r = resolve(*args, **kwargs)
                    if p.db.in_transaction:
                        setattr(r, field, replacement)
                    return r

                with patch.object(p, 'resolve', changed), patch.object(
                        Workspace, '_store', side_effect=AssertionError('premature store')):
                    with self.assertRaisesRegex(ValueError, 'changed append binding'):
                        extend(p, pin)
                self.assertEqual(p.head, pin.generation)
        with MemoryPack() as p:
            pin = seed(p)
            check = layouts.check_layout

            def change_provider(*args, **kwargs):
                info = check(*args, **kwargs)
                p.blocks = object()
                return info

            with patch.object(layouts, 'check_layout', change_provider):
                with self.assertRaisesRegex(ValueError, 'local blocks'):
                    extend(p, pin)

    def test_same_head_intervening_sql_writes(self):
        for external in (False, True):
            with self.subTest(external=external), TemporaryDirectory() as tmp:
                path = Path(tmp) / 'fixture'
                with Package.create(path) as p:
                    pin = seed(p)
                    check = layouts.check_layout

                    def race(*args, **kwargs):
                        info = check(*args, **kwargs)
                        db = sqlite3.connect(path, isolation_level=None) if external else p.db
                        try:
                            db.execute('UPDATE package SET id=?', ('changed',))
                            db.execute('UPDATE package SET id=?', (p.id,))
                        finally:
                            if external:
                                db.close()
                        return info

                    with patch.object(layouts, 'check_layout', race):
                        with self.assertRaisesRegex(ValueError, 'catalog changed'):
                            extend(p, pin)
                    p.verify(expected=pin.generation)

    def test_competing_commit_and_rollback(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp) / 'fixture'
                with Package.create(path, alignment=alignment) as p:
                    pin = seed(p)
                    with patch.object(Workspace, '_publish', side_effect=RuntimeError('abort')):
                        with self.assertRaisesRegex(RuntimeError, 'abort'):
                            extend(p, pin)
                    p.verify(expected=pin.generation)
                    pin = extend(p, pin)
                    check = layouts.check_layout

                    def race(*args, **kwargs):
                        info = check(*args, **kwargs)
                        with Package.open(path, writable=True) as other:
                            with other.workspace(expected=pin.generation) as w:
                                w.put('elsewhere', b'change')
                        return info

                    with patch.object(layouts, 'check_layout', race):
                        with self.assertRaisesRegex(ValueError, 'stale volume|stale generation'):
                            extend(p, pin)
                with Package.open(path) as p:
                    self.assertEqual(p.resolve('item', 'raw').revision, pin.revision)
                    p.verify()
