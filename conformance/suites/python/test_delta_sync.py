# SPDX-License-Identifier: MIT
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ozma_sdk.ozma_delta import Endpoint, Sync, change_ir_storage


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a, self.b = self.root / 'src', self.root / 'dst'
        self.a.mkdir()
        self.b.mkdir()
        self.sync = Sync(Endpoint(self.a), Endpoint(self.b, 'cold'))

    def transfer(self, engine):
        sync = Sync(*self.sync.ends, engine=engine)
        name = 'a b:é.bin'
        (self.a / name).write_bytes(b'\x00\xff' * 4096)
        (self.b / 'extra').write_text('keep')
        plan = json.loads(json.dumps(sync.plan()))
        self.assertFalse((self.b / name).exists())
        self.assertEqual(sync.apply(plan)['status'], 'fulfilled')
        self.assertEqual((self.b / name).read_bytes(), (self.a / name).read_bytes())
        self.assertTrue((self.b / 'extra').exists())
        self.assertEqual(sync.plan()['actions'], [])
        (self.a / name).write_bytes(b'\x00\xfe' * 4096)
        plan = sync.plan('mirror')
        with self.assertRaises(PermissionError):
            sync.apply(plan, allow_replace=True)
        with self.assertRaises(PermissionError):
            sync.apply(plan, allow_remove=True)
        self.assertEqual((self.b / name).read_bytes(), b'\x00\xff' * 4096)
        result = sync.apply(plan, allow_replace=True, allow_remove=True)
        self.assertEqual(result['status'], 'fulfilled', result)
        self.assertFalse((self.b / 'extra').exists())
        self.assertEqual((self.b / name).read_bytes(), (self.a / name).read_bytes())

    def test_native(self):
        self.transfer('local')

    @unittest.skipUnless(shutil.which('rsync'), 'requires rsync')
    def test_rsync(self):
        self.transfer('rsync')

    @unittest.skipUnless(shutil.which('rclone'), 'requires rclone')
    def test_rclone(self):
        self.transfer('rclone')

    def test_bisync(self):
        (self.a / 'left').write_text('1')
        (self.b / 'right').write_text('2')
        first = self.sync.apply(self.sync.plan('bisync'))['baseline']
        (self.a / 'right').write_text('3')
        (self.b / 'left').unlink()
        plan = self.sync.plan('bisync', baseline=first)
        second = self.sync.apply(plan, allow_replace=True, allow_remove=True)['baseline']
        self.assertFalse((self.a / 'left').exists())
        self.assertEqual((self.b / 'right').read_text(), '3')
        (self.a / 'right').write_text('4')
        (self.b / 'right').unlink()
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.sync.apply(self.sync.plan('bisync', baseline=second), allow_remove=True)
        second['files'].clear()
        with self.assertRaises(ValueError):
            self.sync.plan('bisync', baseline=second)

    def test_tier(self):
        src = self.a / 'old'
        src.write_text('history')
        os.utime(src, ns=(100, 100))
        (self.a / 'new').write_text('recent')
        plan = self.sync.plan('tier', modified_before_ns=101)
        result = self.sync.apply(plan)
        self.assertEqual(result['status'], 'fulfilled')
        self.assertTrue(src.exists())
        self.assertFalse((self.b / 'new').exists())
        self.assertEqual(change_ir_storage.current(result['histories']['old'])['selected'], 'left')
        plan = self.sync.plan('tier', modified_before_ns=101, retire=True)
        with self.assertRaises(ValueError):
            self.sync.apply(plan, allow_remove=True)

        def select(name, digest, before, after):
            self.assertEqual(before.read_bytes(), after.read_bytes())
            (self.root / 'pointer').write_text(str(after))
            return 'receipt:1'

        result = self.sync.apply(plan, allow_remove=True, select=select)
        self.assertEqual(result['completed'], [['old', 'selected', 1], ['old', 'removed', 0]])
        self.assertFalse(src.exists())
        state = change_ir_storage.current(result['histories']['old'])
        self.assertEqual(set(state['copies']), {'right'})

    def test_failed_cutover_keeps_copies(self):
        (self.a / 'old').write_text('important')
        plan = self.sync.plan('tier', modified_before_ns=2**63, retire=True)
        result = self.sync.apply(plan, allow_remove=True, select=lambda *_: None)
        self.assertEqual(result['status'], 'partial')
        self.assertTrue((self.a / 'old').exists())
        self.assertTrue((self.b / 'old').exists())
        self.assertIsNotNone(change_ir_storage.current(result['histories']['old'])['pending'])

    def test_stale_and_corrupt(self):
        (self.a / 'file').write_text('a')
        plan = self.sync.plan()
        (self.a / 'file').write_text('b')
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.sync.apply(plan)
        (self.b / 'keep').write_text('retain')
        with patch('ozma_sdk.delta_sync._copy', lambda engine, src, staged, dest: staged.write_text('bad')):
            receipt = self.sync.apply(self.sync.plan('mirror'), allow_remove=True)
        self.assertEqual(receipt['status'], 'partial')
        self.assertTrue((self.b / 'keep').exists())
        self.assertFalse((self.b / 'file').exists())

    def test_unsafe_tree(self):
        with self.assertRaises(ValueError):
            Sync(Endpoint(self.root), Endpoint(self.a))
        (self.a / 'alias').symlink_to(self.b)
        with self.assertRaises(ValueError):
            self.sync.plan('mirror')
