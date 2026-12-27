# SPDX-License-Identifier: MIT
import json
import unittest
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_build as build
from ozma_sdk.ozmapack import Resource
from ozma_sdk.ozmaos_pack import release

HOST = 'x86_64-linux'
OTHER = 'aarch64-linux'
A = 'bin:demo:' + HOST
B = 'bin:other:' + OTHER
KIND = 'org.ozma.executable/1'
HEADER = b'\x7fELF\x02\x01' + bytes(12)


class Projected(Exception):
    pass


class ReleaseBudget(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory()))
        self.out = root / 'never-created'
        self.p = p = stack.enter_context(Package.create(root / 'pack', package_id='synthetic'))
        stack.enter_context(patch.object(build.platform, 'system', return_value='Linux'))
        stack.enter_context(patch.object(build.platform, 'machine', return_value='x86_64'))
        stack.enter_context(patch.object(build.subprocess, 'run', side_effect=AssertionError('compiler')))
        self.raw = {A: HEADER + b'\x3e\0', B: HEADER + b'\xb7\0foreign', 'build:source': b'{}'}
        self.index = release('application', 'demo', '1', 'multi',
                             {k: BytesIO(v) for k, v in self.raw.items()})
        self.full = len(self.index) + sum(map(len, self.raw.values()))
        self.boot = self.full - len(self.raw[B])
        with p.workspace(expected=p.head) as w:
            for key in (A, B):
                _, name, target = key.split(':')
                w.put(key, self.raw[key], kind=KIND, metadata=dict(name=name, target=target))
            w.put('build:source', self.raw['build:source'])
            w.put('release.json', self.index)
            w.put('unrelated', b'x' * 8192)
        self.point = p.head

    def refuse(self, limit, message, boot=None):
        with ExitStack() as stack:
            for obj, attr in [(self.p, 'verify'), (self.p, '_block'), (Resource, 'read'),
                              (Resource, 'open'), (build, 'export'), (build.tempfile, 'TemporaryDirectory')]:
                stack.enter_context(patch.object(obj, attr, side_effect=AssertionError(attr)))
            if boot is None:
                with self.assertRaisesRegex(ValueError, message):
                    build.verified_binaries(self.p, None, HOST, max_logical_bytes=limit)
            with self.assertRaisesRegex(ValueError, message):
                build.executable(self.p, None, self.out, max_logical_bytes=limit,
                                 max_boot_logical_bytes=boot)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.p.db.in_transaction)

    def test_refuse_before_reads(self):
        for bad in (-1, True, False, '1', 1.0):
            self.refuse(bad, 'max_logical_bytes')
            self.refuse(None, 'max_boot_logical_bytes', bad)
        for limit in (0, self.boot, self.full - 1):
            self.refuse(limit, 'release logical')
        self.refuse(self.full, 'boot logical', self.boot - 1)
        self.refuse(None, 'boot logical', 0)

    def test_exact_and_unlimited(self):
        expected = ({A: 'demo'}, self.index)
        self.assertEqual(build.verified_binaries(self.p, self.point, HOST), expected)
        self.assertEqual(build.verified_binaries(self.p, None, HOST, max_logical_bytes=self.full), expected)
        export = build.export
        images = []
        def capture(pack, path, keys, **opts):
            self.assertEqual(keys, sorted([A, 'build:source', 'release.json']))
            self.assertEqual(opts['at'], self.point)
            self.assertEqual(opts.get('max_logical_bytes'), None if not images else self.boot)
            pin = export(pack, path, keys, **opts)
            image = path.read_bytes()
            for i, key in enumerate(keys):
                name, start, size, *_ = build.ENTRY.unpack_from(image, build.PAGE+i*build.ENTRY.size)
                self.assertEqual(name.rstrip(b'\0').decode(), key)
                self.assertEqual(image[start:start+size], self.index if key == 'release.json' else self.raw[key])
            images.append((pin, image))
            raise Projected
        with patch.object(build, 'export', capture), patch.object(self.p, 'verify', wraps=self.p.verify) as check:
            for opts in ({}, dict(max_logical_bytes=self.full, max_boot_logical_bytes=self.boot)):
                with self.assertRaises(Projected):
                    build.executable(self.p, self.point, self.out, **opts)
            self.assertEqual(check.call_count, 2)
        self.assertEqual(images[0], images[1])
        print('validation', self.full, 'selected', self.boot, 'image', len(images[0][1]), 'pin', images[0][0])

    def test_native_source_selection(self):
        p = self.p
        expected = ({A: 'demo'}, self.index)
        limit = self.full
        for rep in ('archive', 'z-alt'):
            data = rep.encode()
            with p.workspace(expected=p.head) as w:
                w.put('build:source', data, rep=rep)
            limit += len(data)
            self.refuse(limit - 1, 'release logical')
            self.assertEqual(build.verified_binaries(p, None, HOST, max_logical_bytes=limit), expected)
        point = p.head
        resources = list(p.resources(at=point))
        with patch.object(p, 'resources', return_value=resources[::-1]):
            self.assertEqual(build.verified_binaries(p, point, HOST), expected)
        keys = [A, 'build:source', 'release.json']
        pin = build.export(p, self.out, keys, at=point, max_logical_bytes=self.boot)
        self.out.unlink()
        alternate = {**self.raw, 'build:source': b'z-alt'}
        index = release('application', 'demo', '1', 'multi',
                        {k: BytesIO(v) for k, v in alternate.items()})
        with p.workspace(expected=p.head) as w:
            w.put('release.json', index)
        with self.assertRaisesRegex(ValueError, 'release mismatch'):
            build.verified_binaries(p, None, HOST)
        with p.workspace(expected=p.head) as w:
            w.retire('build:source')
        with self.assertRaisesRegex(ValueError, 'no compatible binaries'):
            build.verified_binaries(p, None, HOST)
        self.assertEqual(build.verified_binaries(p, point, HOST), expected)
        self.assertEqual(build.export(p, self.out, keys, at=point), pin)
        self.assertEqual(build.verified_binaries(p, self.point, HOST), expected)

    def test_sparse_foreign(self):
        p = self.p
        with p.workspace(expected=p.head) as w:
            rev = w.put('zeros', b'')
        with p.workspace(expected=p.head) as w:
            w.truncate('zeros', 1 << 40, expected=rev, layout='paged')
        sparse = p.resolve('zeros')
        with p.workspace(expected=p.head) as w:
            # Reuse a sparse tree without reading it. Public sparse edits require kind bytes.
            w._revision(B, 'native', KIND, json.dumps(dict(name='other', target=OTHER),
                        separators=(',', ':'), sort_keys=True), (sparse.root, sparse.size, sparse.height))
        self.assertEqual(p.resolve(B).size, 1 << 40)
        self.refuse((1 << 40) + self.boot - 1, 'release logical')
        self.refuse(self.full, 'release logical', self.boot)
        self.assertEqual(build.verified_binaries(p, self.point, HOST, max_logical_bytes=self.full),
                         ({A: 'demo'}, self.index))

    def test_validation_retained(self):
        for key, data, name, target, message in [(B, b'x', 'other', OTHER, 'release mismatch'),
                                                 (A, b'x', 'demo', HOST, 'incompatible ELF')]:
            with self.p.workspace(expected=self.p.head) as w:
                w.put(key, data, kind=KIND, metadata=dict(name=name, target=target))
            with self.assertRaisesRegex(ValueError, message):
                build.executable(self.p, self.p.head, self.out, max_logical_bytes=self.full,
                                 max_boot_logical_bytes=self.boot)
