# SPDX-License-Identifier: MIT
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_edit_costs as api


LIMITS = dict(max_steps=1024, max_requested_bytes=128*1024**2, max_changes=128,
              max_blocks=32768, max_payload_bytes=128*1024**2, max_edges=262144, max_memberships=262144)


def measure(p, base, trace, **kw):
    return api.measure_edit_costs(p, 'test', trace, base_head=base, expected_head=p.head, **(LIMITS | kw))


class EditCosts(unittest.TestCase):
    def test_shared_leaf_stays_live_until_last_layout_restores(self):
        with TemporaryDirectory() as tmp, Package.create(Path(tmp)/'p', package_id='test') as p:
            with p.workspace(expected=p.head) as w:
                for layout in ('stream', 'grouped'):
                    w.put(layout, b'abc', layout=layout)
            base, trace = p.head, []
            for keys, value in [(('stream', 'grouped'), b'X'), (('grouped',), b'a')]:
                with p.workspace(expected=p.head) as w:
                    for key in keys:
                        w.patch(key, 0, value, expected=p.resolve(key).revision)
                trace.append((p.head, len(keys)))
            partial = measure(p, base, trace)
            self.assertEqual(partial.steps[0].added_leaf_bytes, 3)
            # The edited grouped branches are historical, but stream still uses Xbc.
            self.assertEqual(partial.history_only_bytes, partial.steps[0].added_branch_bytes)
            with p.workspace(expected=p.head) as w:
                w.patch('stream', 0, b'a', expected=p.resolve('stream').revision)
            restored = measure(p, base, trace + [(p.head, 1)])
            self.assertEqual(restored.history_only_bytes, partial.history_only_bytes + 3)
            self.assertEqual(restored.retained_bytes, partial.retained_bytes)


    def test_repeat_restore_retire_and_skip(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'test'
                with Package.create(path, package_id='test', alignment=alignment) as p:
                    empty = measure(p, p.head, [])
                    self.assertEqual((empty.requested_bytes, empty.added_bytes, empty.retained_bytes), (0, 0, 0))
                    with p.workspace(expected=p.head) as w:
                        for rep in ('a', 'b'):
                            w.put('key', b'a'*131072, rep=rep)
                    base = p.head
                    trace = [(base, 3)]
                    for value in (b'b', b'a'):
                        with p.workspace(expected=p.head) as w:
                            for rep in ('a', 'b'):
                                w.patch('key', 0, value, rep=rep, expected=p.resolve('key', rep).revision)
                        trace.append((p.head, 2))
                    with p.workspace(expected=p.head) as w:
                        w.retire('key', 'a')
                    trace.append((p.head, 0))
                before = sha256(path.read_bytes()).digest()
                with Package.open(path) as p:
                    with patch.object(p, 'workspace', self.fail):
                        r = measure(p, base, trace)
                    self.assertEqual(r.requested_bytes, 7)
                    self.assertEqual([s.committed for s in r.steps], [False, True, True, True])
                    self.assertEqual([s.changes for s in r.steps], [0, 2, 2, 1])
                    self.assertEqual([s.new_revisions for s in r.steps], [0, 2, 0, 0])
                    self.assertEqual([s.added_blocks for s in r.steps], [0, 2, 0, 0])
                    self.assertEqual(r.steps[1].added_leaf_bytes, 65536)
                    self.assertEqual(r.history_only_bytes, r.added_bytes)
                    self.assertEqual(r.history_only_blocks, 2)
                    self.assertFalse(p.db.in_transaction or p.db.total_changes)
                self.assertEqual(before, sha256(path.read_bytes()).digest())

    def test_exact_and_one_short(self):
        with TemporaryDirectory() as tmp, Package.create(Path(tmp)/'p', package_id='test') as p:
            with p.workspace(expected=p.head) as w:
                w.put('x', b'a'*65536)
            base = p.head
            with p.workspace(expected=base) as w:
                w.append('x', b'b', layout='stream', expected=p.resolve('x').revision)
            trace = [(p.head, 1)]
            full = measure(p, base, trace)
            exact = dict(max_steps=1, max_requested_bytes=1, max_changes=2, max_blocks=3,
                         max_payload_bytes=full.retained_bytes, max_edges=2, max_memberships=4)
            self.assertEqual(measure(p, base, trace, **exact), full)
            for key, value in exact.items():
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'limit'):
                    measure(p, base, trace, **(exact | {key:value-1}))
                for bad in (-1, True, LIMITS[key]+1):
                    with self.assertRaises(ValueError):
                        measure(p, base, trace, **{key:bad})

    def test_scope_and_continuity(self):
        with TemporaryDirectory() as tmp, Package.create(Path(tmp)/'p', package_id='test') as p:
            base = p.head
            with p.workspace(expected=base) as w:
                w.put('x', b'abc')
            one = p.head
            with p.workspace(expected=one) as w:
                w.put('x', b'def')
            for trace in ([], [(p.head, 3)], [(one, True), (p.head, 3)], [(one, 3), (base, 0), (p.head, 3)]):
                with self.assertRaises(ValueError):
                    measure(p, base, trace)
            with self.assertRaises(ValueError):
                api.measure_edit_costs(p, 'test', [], base_head=one, expected_head=one, **LIMITS)
            with patch.object(p, 'blocks', self.fail), self.assertRaises(ValueError):
                measure(p, p.head, [])
            with self.assertRaises(ValueError), p.workspace(expected=p.head):
                measure(p, p.head, [])
            p.db.execute('INSERT INTO blocks VALUES(?,?)', ('0'*64, b'unreferenced'))
            with self.assertRaisesRegex(ValueError, 'unreferenced'):
                measure(p, p.head, [])

    def test_sparse_growth_and_stale_aligned_handle(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'p'
            with Package.create(path, package_id='test', alignment=4096) as p:
                with p.workspace(expected=p.head) as w:
                    w.put('x', b'first', layout='paged')
                base = p.head
                with p.workspace(expected=base) as w:
                    w.sparse_write('x', 1024**2, b'x', layout='paged', expected=p.resolve('x').revision)
                r = measure(p, base, [(p.head, 1)])
                self.assertEqual(r.requested_bytes, 1)
                self.assertLess(r.added_bytes, 1024**2)
                with Package.open(path, writable=True) as other:
                    with other.workspace(expected=other.head) as w:
                        w.put('y', b'y')
                with self.assertRaisesRegex(ValueError, 'stale volume'):
                    measure(p, p.head, [])
