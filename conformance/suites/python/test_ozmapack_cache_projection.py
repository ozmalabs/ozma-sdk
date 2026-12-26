# SPDX-License-Identifier: MIT
"""Explicit selected owners, sparse aliases and actual thin-cache behavior."""

import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk.ozmapack import PAGE, Package, Resource, _leaf
from ozma_sdk.ozmapack_cache_projection import Declaration, project_cache_claims
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_requirements import Request, Requirement


def declare(pin, source, name='hot', decision='allow'):
    cache = (('ram', decision), ('disk', 'deny')) if decision else (('disk', 'deny'),)
    rule = Requirement(source, (), cache) if source else None
    return Declaration(Request(pin, rule), name)


class Projection(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.page = b'A' * PAGE
        self.a, self.old_tail, self.new_tail = map(_leaf, (self.page, b'old', b'new'))

    def build(self, alignment=None, thin=False):
        path = self.base / f'{alignment}.ozma'
        with Package.create(path, package_id='example', alignment=alignment) as p:
            with p.workspace(expected=p.head) as w:
                old = w.put('db', self.page + b'old', layout='paged')
                first = w.put('page', self.page)
                w.put('unlisted', self.page)
                empty = w.put('disk', b'')
            self.old = Pin(p.head, 'db', 'native', old)
            self.empty = Pin(p.head, 'disk', 'native', empty)
            with p.workspace(expected=p.head) as w:
                copy = w.clone('db', p.resolve('db'), rep='archive')
                new = w.patch('db', PAGE, b'new', expected=old)
                disk = w.truncate('disk', 1 << 40, layout='paged', expected=empty)
            self.disk = Pin(p.head, 'disk', 'native', disk)
            self.new = Pin(p.head, 'db', 'native', new)
            with p.workspace(expected=p.head) as w:
                w.retire('db')
                clone = w.clone('copy', p.resolve('disk'))
            self.clone = Pin(p.head, 'copy', 'native', clone)
            self.archive = Pin(p.head, 'db', 'archive', copy)
            self.page_pin = Pin(p.head, 'page', 'native', first)
            self.head = p.head
            if thin:
                self.store = {}
                p.thin(self.base/'thin', publish=self.store.__setitem__)
        return path

    def project(self, p, declarations, **overrides):
        kwargs = dict(scopes=('ram', 'disk'), scope='ram', partitions=('hot', 'cold'))
        kwargs.update(overrides)
        return project_cache_claims(p, 'example', declarations, **kwargs)

    def test_retained_mixed_layouts_and_read_only(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), Package.open(self.build(alignment)) as p:
                p.verify(expected=self.head)
                with self.assertRaises(KeyError):
                    p.resolve('db')
                declarations = [declare(self.old, 'old'), declare(self.new, 'new', 'cold'),
                                declare(self.archive, 'copy'), declare(self.page_pin, 'root')]
                p.db.execute('PRAGMA query_only=ON')
                changes = p.db.total_changes
                sql = []
                p.db.set_trace_callback(sql.append)
                report = self.project(p, declarations)
                p.db.set_trace_callback(None)
                self.assertTrue(sql and all(q.lstrip().startswith('SELECT ') for q in sql))
                self.assertEqual(p.db.total_changes, changes)
                self.assertIsNone(p.block_cache_info())
                self.assertEqual(report.roots[0], report.roots[2])
                self.assertEqual(report.roots[3], self.a)
                self.assertEqual(set(report.leaves), {self.a, self.old_tail, self.new_tail})
                self.assertEqual(report.leaves[self.a].references, (0, 1, 2, 3))
                self.assertTrue(report.leaves[self.a].partition_conflict)
                self.assertEqual(report.claims.count((self.a, None)), 4)
                self.assertEqual(report.claims.count((self.old_tail, 'hot')), 2)
                self.assertEqual(report.claims.count((self.new_tail, 'cold')), 1)
                self.assertEqual(len(report.claims), 7)
                self.assertEqual(report.coverage, 'supplied requests only')
                self.assertEqual(report.authority, 'none')
                with self.assertRaises(TypeError):
                    report.leaves[self.a] = None

    def test_individual_vetoes_and_provenance(self):
        with Package.open(self.build()) as p:
            good = declare(self.page_pin, 'ok')
            others = [declare(self.page_pin, 'deny', decision='deny'),
                      declare(self.page_pin, 'silent', decision=None), declare(self.page_pin, None),
                      declare(self.page_pin, 'unknown', 'other'), declare(self.page_pin, 'missing', None),
                      declare(self.page_pin, 'conflict', 'cold')]
            for item in others:
                for pair in ([good, item], [item, good]):
                    self.assertEqual(self.project(p, pair).claims, ((self.a, None),)*2)
            result = self.project(p, [good] + others)
            row = result.leaves[self.a]
            self.assertTrue(row.permission_conflict and row.partition_conflict)
            self.assertEqual(row.denied, (1,))
            self.assertEqual(row.unspecified, (2, 3))
            self.assertEqual(row.missing_requirements, (3,))
            self.assertEqual(row.unknown_partitions, (4,))
            self.assertEqual(row.missing_partitions, (5,))
            self.assertEqual(result.declarations[1].request.requirement.source, 'deny')
            self.assertEqual(result.claims, ((self.a, None),)*7)

    def test_scope_and_incomplete_selection(self):
        with Package.open(self.build()) as p:
            declarations = [declare(self.page_pin, 'page')]
            self.assertEqual(p.resolve('unlisted').root, self.a)
            selected = self.project(p, declarations)
            self.assertEqual(selected.claims, ((self.a, 'hot'),))
            self.assertEqual(selected.authority, 'none')
            forbidden = self.project(p, declarations, scope='disk')
            self.assertEqual(forbidden.leaves[self.a].denied, (0,))
            self.assertEqual(forbidden.claims, ((self.a, None),))
            unsupported = self.project(p, declarations, scope='peer')
            self.assertFalse(unsupported.supported)
            self.assertEqual(unsupported.claims, ((self.a, None),))
            self.assertEqual(unsupported.leaves[self.a].unspecified, (0,))
            declarations.append(declare(self.archive, 'retained', decision='deny'))
            self.assertIsNone(self.project(p, declarations).leaves[self.a].owner)
            self.assertEqual(len(selected.declarations), 1)

    def test_shared_sparse_subtrees(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), Package.open(self.build(alignment)) as p:
                items = [declare(self.disk, 'original'), declare(self.clone, 'alias'),
                         declare(self.empty, 'empty', None)]
                with patch.object(Resource, 'read', side_effect=AssertionError), \
                        patch.object(p, 'block', wraps=p.block) as reads:
                    report = self.project(p, items)
                    self.assertEqual(reads.call_count, 7)
                zero = _leaf(bytes(PAGE))
                self.assertEqual(report.leaves[zero].references, (0, 1))
                self.assertEqual(report.claims.count((zero, 'hot')), 2)
                self.assertEqual(report.claims.count((_leaf(b''), None)), 1)
                self.assertEqual(len(report.claims), 3)
                items[1] = declare(self.clone, 'alias', decision='deny')
                self.assertEqual(self.project(p, items).claims.count((zero, None)), 2)

    def test_landed_cache_bypasses_ambiguous_and_rechecks_grants(self):
        with Package.open(self.build(thin=True)) as local:
            report = self.project(local, [declare(self.old, 'one'), declare(self.new, 'two', 'cold')])
        live = True
        with Package.open(self.base/'thin', blocks=self.store.__getitem__) as p:
            with self.assertRaises(ValueError):
                self.project(p, report.declarations)
            p.enable_block_cache(max_bytes=2*PAGE, authorize=lambda k: live and k in self.store,
                                 admit=lambda *_: True, partitions={'hot': PAGE, 'cold': PAGE},
                                 claims=report.claims)
            for pin, tail in ((self.old, b'old'), (self.new, b'new')):
                r = p.resolve('db', at=pin.generation)
                for _ in range(2):
                    self.assertEqual(r.read(0, PAGE+3), self.page + tail)
            info = p.block_cache_info()
            self.assertEqual((info['bypasses'], info['hits']), (4, 2))
            self.assertEqual(info['partitions']['hot']['resident'], (self.old_tail,))
            self.assertEqual(info['partitions']['cold']['resident'], (self.new_tail,))
            self.assertNotIn(self.a, info['resident'])
            live = False
            with self.assertRaises(PermissionError):
                r.read(PAGE, 1)
            self.assertNotIn(self.new_tail, p.block_cache_info()['resident'])

    def test_landed_cache_restrictive_claims_stay_cold(self):
        with Package.open(self.build(thin=True)) as local:
            good = declare(self.page_pin, 'allowed')
            for item, scope in ((declare(self.page_pin, 'restricted', decision='deny'), 'ram'),
                                (declare(self.page_pin, 'unknown', 'unknown'), 'ram'),
                                (declare(self.page_pin, 'absent', None), 'ram'),
                                (declare(self.page_pin, None), 'ram'),
                                (declare(self.page_pin, 'silent', decision=None), 'ram'),
                                (declare(self.page_pin, 'second'), 'peer')):
                result = self.project(local, [good, item], scope=scope)
                with self.subTest(item=item, scope=scope), \
                        Package.open(self.base/'thin', blocks=self.store.__getitem__) as p:
                    p.enable_block_cache(max_bytes=2*PAGE, authorize=self.store.__contains__,
                                         admit=lambda *_: True, partitions={'hot': PAGE, 'cold': PAGE},
                                         claims=result.claims)
                    for _ in range(2):
                        self.assertEqual(p.resolve('page').read(0, 1), b'A')
                    info = p.block_cache_info()
                    self.assertEqual((info['bypasses'], info['admissions'], info['hits']), (2, 0, 0))
                    self.assertFalse(info['resident'])

    def test_invalid_inputs_and_provider_boundaries(self):
        with Package.open(self.build(4096)) as p:
            good = declare(self.old, 'old')
            for items in ([], [None], [good, good], [good]*129, [replace(good, partition='')],
                          [declare(replace(self.old, revision='0'*64), 'bad')]):
                with self.assertRaises(ValueError):
                    self.project(p, items)
            for names in ((), ('x', 'x'), ('',), ('x',)*65, 'hot'):
                with self.assertRaises(ValueError):
                    self.project(p, [good], partitions=names)
            with self.assertRaises(ValueError):
                self.project(p, [good], scopes=('ram',))
            with self.assertRaises(ValueError):
                project_cache_claims(p, 'wrong', [good], scopes=('ram', 'disk'), scope='ram', partitions=('hot',))
            with patch.object(p.volume, 'provider', self.fail), self.assertRaises(ValueError):
                self.project(p, [good])


if __name__ == '__main__':
    unittest.main()
