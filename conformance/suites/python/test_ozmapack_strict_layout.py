# SPDX-License-Identifier: MIT
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import check_layout, check_layout_large, check_layout_strict
from test_ozmapack_layouts import MemoryPack


class StrictLayout(unittest.TestCase):
    def test_equal_lengths_different_fanout(self):
        for alignment in (None, 4096, 65536):
            with TemporaryDirectory() as tmp, Package.create(Path(tmp)/'x', alignment=alignment) as p:
                pins = []
                for sizes in ([1000]*24, [10]+[1]*24):
                    with p.workspace(expected=p.head) as w:
                        root = w._store(None, [w._store(bytes(n)) for n in sizes])
                        rev = w._revision('x', 'native', 'bytes', '{}', (*root, 1))
                    pin = Pin(p.head, 'x', 'native', rev)
                    pins.append(pin)
                    result = check_layout(p, p.id, pin)
                    self.assertEqual(result.compatible, ())
                    self.assertEqual(result.edges, len(sizes))
                    self.assertEqual(check_layout_strict(p, p.id, pin, max_nodes=result.nodes,
                                                         max_edges=len(sizes)), result)
                lengths = [len(p.block(p.resolve('x', at=pin.generation).root)) for pin in pins]
                self.assertEqual(lengths, [1788, 1788])
                with self.assertRaisesRegex(ValueError, 'layout edge limit'):
                    check_layout_strict(p, p.id, pins[1], max_nodes=3, max_edges=24)
                p.verify(expected=p.head)

    def test_empty_leaf_limits_and_pin(self):
        with MemoryPack() as p:
            for data in (b'', b'leaf'):
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', data)
                pin = Pin(p.head, 'x', 'native', rev)
                self.assertEqual(check_layout_strict(p, p.id, pin, max_nodes=1, max_edges=0), check_layout(p, p.id, pin))
                for n, e in ((0, 0), (True, 0), (32769, 0), (1, 262145), (1, -1)):
                    with self.assertRaises(ValueError):
                        check_layout_strict(p, p.id, pin, max_nodes=n, max_edges=e)
                with self.assertRaisesRegex(ValueError, 'revision mismatch'):
                    check_layout_strict(p, p.id, replace(pin, revision='0'*64), max_nodes=1, max_edges=0)
            p.blocks = lambda k: self.fail('provider called')
            with self.assertRaisesRegex(ValueError, 'committed local'):
                check_layout_strict(p, p.id, pin, max_nodes=1, max_edges=0)

    def test_shared_subtree_and_corruption(self):
        for alignment in (None, 4096, 65536):
            with TemporaryDirectory() as tmp, Package.create(Path(tmp)/'x', alignment=alignment) as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', b'')
                with p.workspace(expected=p.head) as w:
                    rev = w.paged_truncate('x', 1 << 40, expected=rev, max_nodes=1, max_edges=0)
                pin = Pin(p.head, 'x', 'native', rev)
                ordinary = check_layout_large(p, p.id, pin, max_nodes=6, max_edges=272)
                self.assertEqual(check_layout_strict(p, p.id, pin, max_nodes=6, max_edges=272), ordinary)
                with self.assertRaisesRegex(ValueError, 'layout edge limit'):
                    check_layout_strict(p, p.id, pin, max_nodes=6, max_edges=271)
                with self.assertRaisesRegex(ValueError, 'layout node limit'):
                    check_layout_strict(p, p.id, pin, max_nodes=5, max_edges=272)
                raw = p.block(ordinary.root)
                with patch.object(p, 'block', return_value=raw[:-1]+b'!'):
                    with self.assertRaisesRegex(ValueError, 'corrupt branch'):
                        check_layout_strict(p, p.id, pin, max_nodes=6, max_edges=272)

    def test_invalid_structure(self):
        with MemoryPack() as p:
            for children, n in [([['1'*64, 1]], 2), ([['1'*64, 1], ['1'*64, 2]], 3),
                                ([['1'*64, 1]]*65, 65), ([['1'*64, 65537]], 65537),
                                ([['g'*64, 1]], 1), ([['1'*64, True]], 1)]:
                raw = json.dumps(['branch', children], separators=(',', ':')).encode()
                key = sha256(raw).hexdigest()
                with p.workspace(expected=p.head) as w:
                    p.db.execute('INSERT INTO blocks VALUES(?,?)', (key, raw))
                    rev = w._revision('x', 'native', 'bytes', '{}', (key, n, 1))
                pin = Pin(p.head, 'x', 'native', rev)
                for check in (check_layout_large, check_layout_strict):
                    with self.assertRaises(ValueError):
                        check(p, p.id, pin, max_nodes=100, max_edges=100)
