from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import sqlite3
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack import Resource
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_schedule_live import RangeTrial, measure_schedule_passes
from ozma_sdk.ozmapack_schedule_comparison import Phase, Receipt, Request, compare_schedule_prefixes


class LiveRanges(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.path = root/'thin'
        self.payload = {}
        with Package.create(root/'base', package_id='trial') as p:
            with p.workspace(expected=p.head) as w:
                w.put('a', b'x'*8192 + b'!', layout='paged')
                w.put('empty', b'')
                w.put('s', b'')
            self.old = Pin(p.head, 'a', 'native', p.resolve('a').revision)
            with p.workspace(expected=p.head) as w:
                w.put('a', b'B'*65536 + b'xy')
                w.sparse_write('s', 8192, b'z', layout='paged', expected=p.resolve('s').revision)
            self.new = Pin(p.head, 'a', 'native', p.resolve('a').revision)
            self.empty = Pin(p.head, 'empty', 'native', p.resolve('empty').revision)
            self.sparse = Pin(p.head, 's', 'native', p.resolve('s').revision)
            p.verify(expected=p.head)
            p.thin(self.path, publish=self.payload.__setitem__)
        self.plan = RangeTrial('trial', self.new.generation, sha256(self.path.read_bytes()).hexdigest(),
                               'f'*64, ((self.old, 4095, 4098), (self.new, 65535, 3), (self.empty, 0, 0)),
                               2, 1 << 20, 20, 4*(8193+65538))
        self.grants = []
        self.fetches = []
        self.checks = []

    def measure(self, plan=None, **kwargs):
        plan = plan or self.plan

        def confirm(path, trial):
            self.checks.append(trial)
            return path == self.path.resolve() and trial is plan

        def authorize(pin, key):
            self.grants.append((pin, key))
            return key in self.payload and pin in (self.old, self.new, self.sparse)

        def fetch(key):
            self.fetches.append(key)
            return self.payload[key]

        args = dict(confirm=confirm, authorize=authorize, fetch=fetch, admit=lambda *_: True)
        return measure_schedule_passes(self.path, plan, **(args | kwargs))

    def partitioned(self):
        keys = {v: k for k, v in self.payload.items()}
        x, tail, y = keys[b'x'*4096], keys[b'!'], keys[b'xy']
        a, b = (self.old, 0, 1), (self.new, 65536, 1)
        return replace(self.plan, demands=(b, a, (self.old, 8192, 1), b, a), cache_bytes=4098,
                       partitions=(('left', 4096), ('right', 2)),
                       claims=((x, 'left'), (tail, 'left'), (y, 'right'), (x, 'left')))

    def test_partition_eviction_and_grants(self):
        plan = self.partitioned()
        with patch.object(Package, 'open', wraps=Package.open) as opened:
            rows = self.measure(plan)
            self.assertEqual(opened.call_count, 2)  # cold and one shared cached reader
        self.assertEqual([(p.calls, p.bytes, p.hits) for p in rows],
                         [(5, 8197, 0), (4, 8195, 1), (2, 4097, 3), (2, 4097, 3)])
        self.assertEqual(len(self.grants), 23)
        self.assertEqual(self.checks, [plan, plan])
        self.assertNotEqual(rows, self.measure(replace(plan, partitions=None, claims=None)))
        # Spare capacity in another partition must never make a 4096-byte leaf eligible.
        small = replace(plan, partitions=(('left', 4095), ('right', 3)))
        self.assertEqual(self.measure(small)[-1].bytes, 8192)

    def test_partition_bypass_is_sticky(self):
        plan = self.partitioned()
        x, owner = plan.claims[0]
        plan = replace(plan, demands=((self.old, 0, 1),)*2)
        for name in (None, 'missing', 'right'):
            for claims in (((x, name), (x, owner)), ((x, owner), (x, name), (x, owner)), ()):
                with self.subTest(claims=claims):
                    passes = self.measure(replace(plan, claims=claims), admit=lambda *_: self.fail('bypass'))
                    self.assertTrue(all((p.calls, p.hits) == (2, 0) for p in passes))
        self.assertTrue(all(p.hits == 0 for p in self.measure(replace(plan, partitions=(('left', 0),)))))

    def test_partition_preflight_and_confirmation(self):
        plan = self.partitioned()
        for bad in (dict(partitions=None), dict(claims=None), dict(partitions=()),
                    dict(partitions=(('a', 1), ('a', 1))), dict(partitions=(('a', True),)),
                    dict(partitions=(('a', -1),)), dict(cache_bytes=4097),
                    dict(partitions=tuple((str(i), 1) for i in range(65))),
                    dict(claims=(plan.claims[0],)*65537), dict(claims=list(plan.claims)),
                    dict(claims=(list(plan.claims[0]),)), dict(claims=(('bad', None),)),
                    dict(claims=(('f'*64, False),)), dict(partitions=[('left', 4096)])):
            with self.subTest(fields=list(bad)), self.assertRaises(ValueError):
                self.measure(replace(plan, **bad))
        self.assertFalse(self.checks or self.fetches)
        for changed in (replace(plan, claims=plan.claims[:-1]), replace(plan, partitions=plan.partitions[::-1])):
            with self.assertRaises(PermissionError):
                self.measure(changed, confirm=lambda path, trial: trial == plan)
        self.assertFalse(self.fetches)
        flags = iter((True, False))
        with self.assertRaises(PermissionError):
            self.measure(plan, confirm=lambda path, trial: trial == plan and next(flags))
        grants = iter(range(1, 24))
        with self.assertRaises(PermissionError):
            self.measure(plan, authorize=lambda *_: next(grants) != 11)  # warm hit

    def test_order_history_and_comparison(self):
        passes = self.measure()
        self.assertEqual([(x.index, x.calls, x.bytes, x.hits) for x in passes],
                         [(-1, 5, 73731, 0), (0, 4, 69635, 1), (1, 0, 0, 5), (2, 0, 0, 5)])
        self.assertEqual(self.checks, [self.plan]*2)
        self.assertEqual(len(self.grants), 24)
        self.assertEqual([p for p, _ in self.grants[:20]], ([self.old]*3 + [self.new]*2)*4)
        self.assertEqual(len(self.fetches), 9)
        q = Request('a'*64, 4096, ('b'*64,), ('c'*64,), 2, 999999, 99)
        phase = Phase(q.phases[0], passes, 0, 0, 0, 99, 150, 999999, 'd'*64, self.plan.trial)
        r = Receipt(q.workload, 4096, q.schedules[0], 2, 99, (phase,))
        result = compare_schedule_prefixes(q, (r,), confirm=lambda a, b: a is q and b is r)
        self.assertEqual(result.rows[0].axes[:2], (4, 69635))
        self.assertEqual(self.measure(), passes)

    def test_zero_sparse_and_bypass(self):
        empty = replace(self.plan, demands=((self.empty, 0, 0),), max_accesses=0, max_leaf_bytes=0, warm=0)
        self.assertEqual([x.calls for x in self.measure(empty)], [0, 0])
        sparse = replace(self.plan, demands=((self.sparse, 0, 8193),), warm=1)
        self.assertEqual([(x.bytes, x.hits) for x in self.measure(sparse)], [(8193, 0), (4097, 1), (0, 3)])
        for item in self.measure(admit=lambda *_: False):
            self.assertEqual((item.calls, item.bytes, item.hits), (5, 73731, 0))
        stream = replace(self.plan, demands=((self.new, 1, 1),), warm=8, max_leaf_bytes=655360)
        self.assertEqual([x.bytes for x in self.measure(stream)], [65536, 65536]+[0]*8)

    def test_preflight_limits_and_bindings(self):
        for changes in (dict(max_accesses=19), dict(max_leaf_bytes=self.plan.max_leaf_bytes-1),
                        dict(warm=True), dict(warm=9), dict(cache_bytes=-1), dict(head='0'*64),
                        dict(package='other'), dict(catalog='1'*64), dict(trial='bad'), dict(demands=()),
                        dict(demands=((self.old, 0, 8194),)), dict(demands=((self.old, False, 1),)),
                        dict(demands=((self.old, 0, 1), (replace(self.new, revision=self.old.revision), 0, 1)))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.measure(replace(self.plan, **changes))
        self.assertFalse(self.fetches)
        self.path = self.path.with_name('base')
        with self.assertRaisesRegex(ValueError, 'external range leaf'):
            self.measure(replace(self.plan, catalog=sha256(self.path.read_bytes()).hexdigest()))

    def test_revocations_and_replacement(self):
        for stop in (1, 6, 11, 24):
            counter = iter(range(1, 26))
            with self.assertRaises(PermissionError):
                self.measure(authorize=lambda *_: 1 if next(counter) == stop else True)
        for decisions in ((1,), (True, False)):
            sequence = iter(decisions)
            with self.assertRaises(PermissionError):
                self.measure(confirm=lambda *_: next(sequence))

        def swap(path, plan):
            if self.fetches:
                shutil.copyfile(path, path.with_name('other'))
                path.with_name('other').replace(path)
            return True

        self.fetches.clear()
        with self.assertRaisesRegex(ValueError, 'history or counters'):
            self.measure(confirm=swap)

    def test_read_failure_and_unobserved(self):
        def broken(key):
            if len(self.payload[key]) == 1:
                raise OSError('provider interrupted')
            return self.payload[key]

        with self.assertRaises(OSError):
            self.measure(fetch=broken)
        with self.assertRaises(ValueError):
            self.measure(fetch=lambda key: b'?'*len(self.payload[key]))
        with patch.object(Resource, 'read', lambda r, off, n: bytes(n)), self.assertRaisesRegex(ValueError, 'incomplete'):
            self.measure()

    def test_same_head_catalog_change(self):
        db = sqlite3.connect(self.path)
        try:
            db.execute('PRAGMA application_id').fetchone()
            db.execute('PRAGMA schema_version=101')
            db.commit()
        finally:
            db.close()
        with Package.open(self.path) as changed:
            self.assertEqual(changed.head, self.plan.head)
        with self.assertRaisesRegex(ValueError, 'wrong catalog history'):
            self.measure()
        self.assertFalse(self.fetches)

    def test_last_warm_failure(self):
        def interrupted(key):
            self.fetches.append(key)
            if len(self.fetches) == 20:
                raise OSError('last warm leaf unavailable')
            return self.payload[key]

        with self.assertRaisesRegex(OSError, 'last warm leaf'):
            self.measure(fetch=interrupted, admit=lambda *_: False)
        self.assertEqual(len(self.fetches), 20)
        self.assertEqual(len(self.checks), 1)

    def test_verification_pollution(self):
        read = Resource.read
        for cached in (False, True):
            def polluted(item, offset, n):
                data = read(item, offset, n)
                if (item.pack.block_cache_info() is not None) == cached:
                    item.pack.verify(expected=self.plan.head)
                return data
            with patch.object(Resource, 'read', polluted), self.assertRaisesRegex(ValueError, 'unrelated range traffic'):
                self.measure()

    def test_hit_counter_corruption(self):
        traffic = Package.block_cache_traffic

        def altered(pack):
            result = traffic(pack)
            if result['cached_leaf_bytes']:
                result['cached_leaf_bytes'] -= 1
            return result

        with patch.object(Package, 'block_cache_traffic', altered), self.assertRaisesRegex(ValueError, 'range hits'):
            self.measure()
