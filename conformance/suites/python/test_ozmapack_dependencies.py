# SPDX-License-Identifier: MIT
"""Pinned dependency enumeration against real SDK trees."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk.ozmapack import CHUNK, PAGE, Package, Resource
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from test_ozmapack_layouts import MemoryPack


def pin(p, name, rep='native', at=None):
    point = p.head if at is None else at
    return Pin(point, name, rep, p.resolve(name, rep, at=point).revision)


class Dependencies(unittest.TestCase):
    def test_reopened_shared_page_has_two_owners(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp) / 'resources.ozma'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        w.put('source', b'x' * PAGE)
                        w.put('table', b'x' * PAGE + b'y', layout='paged')
                    requests = [pin(p, 'source'), pin(p, 'table')]
                with Package.open(path) as p:
                    result = dependencies(p, requests)
                    source, table = result.roots
                    self.assertEqual(result.blocks[table].children[0], source)
                    self.assertEqual(result.blocks[source].references, (0, 1))
                    self.assertEqual(result.blocks[table].references, (1,))
                    self.assertEqual(len(result.blocks), 3)

    def test_shared_root_child_history_and_representation(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                w.put('one', b'a' * PAGE)
                rev = w.put('db', b'a' * PAGE + b'b' * PAGE, layout='paged')
                w.put('excluded', b'unrequested')
            old = pin(p, 'db')
            with p.workspace(expected=p.head) as w:
                w.clone('db', p.resolve('db'), rep='copy')
                w.patch('db', PAGE, b'C', expected=rev)
            current = pin(p, 'db')
            copy = pin(p, 'db', 'copy')
            with p.workspace(expected=p.head) as w:
                w.retire('db')
            pins = [old, current, copy, pin(p, 'one'), pin(p, 'db', 'copy'), old]
            with patch.object(p, 'block', wraps=p.block) as reads:
                result = dependencies(p, pins)
                self.assertEqual(reads.call_count, 5)
            self.assertEqual(result.pins, tuple(pins))
            self.assertEqual(result.package_id, p.id)
            a, b, c, leaf, retained, repeat = result.roots
            self.assertEqual((c, retained, repeat), (a, a, a))
            self.assertEqual(result.blocks[a].references, (0, 2, 4, 5))
            self.assertEqual(result.blocks[b].references, (1,))
            self.assertEqual(result.blocks[leaf].references, tuple(range(6)))
            self.assertEqual(result.blocks[leaf].height, 0)
            self.assertEqual(result.blocks[a].children[0], leaf)
            self.assertEqual(result.blocks[result.blocks[a].children[1]].references, (0, 2, 4, 5))
            self.assertNotIn(p.resolve('excluded').root, result.blocks)

    def test_sparse_dag_limits_and_no_payload_stream(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('d', b'')
            empty = pin(p, 'd')
            with p.workspace(expected=p.head) as w:
                w.truncate('d', 1 << 40, layout='paged', expected=rev)
            request = [pin(p, 'd')] * 2
            p.db.execute('PRAGMA query_only=ON')
            with patch.object(Resource, 'read', side_effect=AssertionError), \
                    patch.object(p, 'block', wraps=p.block) as reads:
                inv = dependencies(p, request, max_blocks=6, max_edges=272, max_memberships=12)
                self.assertEqual(reads.call_count, 6)
            self.assertEqual(sum(d.block_bytes for d in inv.blocks.values()), 25308)
            self.assertEqual(sum(len(d.children) for d in inv.blocks.values()), 272)
            self.assertEqual(inv.blocks[inv.roots[0]].logical_bytes, 1 << 40)
            self.assertTrue(all(d.references == (0, 1) for d in inv.blocks.values()))
            self.assertTrue(all(len(set(d.children)) <= 1 for d in inv.blocks.values()))
            for limits in ({'max_blocks': 5}, {'max_edges': 271}, {'max_memberships': 11},
                           {'max_blocks': True}, {'max_edges': -1}, {'max_memberships': 65537}):
                with self.assertRaises(ValueError):
                    dependencies(p, request, **limits)
            inv = dependencies(p, [empty], max_edges=0)
            self.assertEqual(inv.blocks[inv.roots[0]].block_bytes, 0)

    def test_stop_before_next_block_and_check_all_pins_first(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                w.put('d', b''.join(bytes([n]) * PAGE for n in range(48)), layout='paged')
            d = pin(p, 'd')
            with patch.object(p, 'block', wraps=p.block) as reads:
                with self.assertRaisesRegex(ValueError, 'revision mismatch'):
                    dependencies(p, [d, Pin(d.generation, 'd', 'native', '0' * 64)])
                self.assertEqual(reads.call_count, 0)
                with self.assertRaisesRegex(ValueError, 'block limit'):
                    dependencies(p, [d], max_blocks=7)
                self.assertEqual(reads.call_count, 7)
            self.assertEqual(len(dependencies(p, [d]).blocks), 52)

    def test_bad_pin_and_local_only(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                w.put('d', b'data')
            d = pin(p, 'd')
            for pins in ([], [d] * 129, [None], [Pin(None, 'd', 'native', d.revision)],
                         [Pin(d.generation, 'd', 'native', '0' * 64)],
                         [Pin('0' * 64, 'd', 'native', d.revision)],
                         [Pin(d.generation, 'd', 'other', d.revision)]):
                with self.assertRaises((ValueError, KeyError)):
                    dependencies(p, pins)
            with self.assertRaises(ValueError), p.workspace(expected=p.head):
                dependencies(p, [d])
            p.blocks = lambda _: self.fail('external block request')
            with self.assertRaises(ValueError):
                dependencies(p, [d])

    def test_corruption_and_missing_child(self):
        for sql in ("UPDATE blocks SET data=x'01' WHERE hash=?", 'DELETE FROM blocks WHERE hash=?'):
            with MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    w.put('d', bytes(CHUNK + 1))
                r = p.resolve('d')
                child = p._block(r.root, r.size, r.height)[1][0]
                p.db.execute(sql, (child,))
                with self.assertRaises(ValueError):
                    dependencies(p, [pin(p, 'd')])

    def test_conflicting_child_lengths(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                leaf = w._store(b'x')
                root = w._store(None, [leaf, (leaf[0], 2)])
                w._revision('d', 'native', 'bytes', '{}', (*root, 1))
            with self.assertRaisesRegex(ValueError, 'inconsistent block shape'):
                dependencies(p, [pin(p, 'd')])


if __name__ == '__main__':
    unittest.main()
