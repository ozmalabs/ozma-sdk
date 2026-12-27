# SPDX-License-Identifier: MIT
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack_disk import SPAN, Volume
from ozma_sdk.ozmapack_snapshot_readback import check_snapshot_readback


class Readback(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.src, self.dst = folder/'source', folder/'snapshot'
        with Package.create(self.src, alignment=65536, package_id='test') as p:
            with p.workspace(expected=p.head) as w:
                w.put('one',b'old data')
            self.old = p.head
            with p.workspace(expected=p.head) as w:
                w.retire('one')
                w.put('two',b'xyz'*50000,layout='paged')
            self.head = p.head
            p.snapshot(self.dst,alignment=4096)
        self.args = dict(expected_package='test', expected_head=self.head, alignment=4096,
                         max_length=self.dst.stat().st_size, max_bytes=2**20, max_blocks=256)

    def check(self, a, b, **kw):
        return check_snapshot_readback(a,b,**(self.args | kw))

    def test_snapshot_error_before_and_after_destination_link(self):
        link = os.link
        before = sha256(self.src.read_bytes()).digest()
        for linked in (False, True):
            with self.subTest(linked=linked):
                target = self.dst.with_name(f'export-{linked}')

                def interrupt(staged, path):
                    self.assertEqual(path, target)
                    if linked:
                        link(staged, path)
                    raise OSError('interrupted export')

                with Package.open(self.src) as source:
                    with patch.object(os, 'link', interrupt), self.assertRaisesRegex(OSError, 'interrupted export'):
                        source.snapshot(target, alignment=4096)
                    self.assertFalse(source.db.in_transaction)
                self.assertEqual(target.exists(), linked)
                with Package.open(self.src) as source:
                    source.verify(expected=self.head)
                    if linked:
                        with Package.open(target) as copy:
                            copy.verify(expected=self.head)
                            self.check(source, copy, max_length=target.stat().st_size)
                self.assertEqual(sha256(self.src.read_bytes()).digest(), before)


    def test_edited_copy_requires_a_new_snapshot_even_at_matching_head(self):
        from ozma_sdk.ozmapack_snapshot_estimate import estimate_aligned_snapshot

        fresh = self.dst.parent/'fresh'
        with Package.open(self.src) as a, Package.open(self.dst) as b:
            self.check(a,b)
            self.assertEqual(a.verify(expected=self.head),b.verify(expected=self.head))
        with Package.open(self.dst,writable=True) as p:
            with p.workspace(expected=self.head) as w:
                w.patch('two',0,b'new',expected=p.resolve('two').revision)
            head = p.head
        with Package.open(self.dst) as edited:
            estimate = estimate_aligned_snapshot(edited,'test',expected_head=head,alignment=4096,
                                                 max_bytes=2**20,max_blocks=256,max_catalog_start=2**22)
            self.assertEqual(estimate.source_serial,1)
            edited.snapshot(fresh)
            with Package.open(fresh) as copy:
                self.assertEqual(copy.verify(expected=head),edited.verify(expected=head))
                self.assertEqual(copy.resolve('two',at=self.head).read(0,3),b'xyz')
                self.assertEqual(copy.resolve('two').read(0,3),b'new')
                self.assertEqual(self.check(edited,copy,expected_head=head,max_length=2**22).estimate,estimate)
                with self.assertRaisesRegex(ValueError,'fresh snapshot'):
                    self.check(copy,edited,expected_head=head,max_length=2**22)

    def test_history_exact_limits_and_no_mutation(self):
        def hashes():
            return [sha256(path.read_bytes()).digest() for path in (self.src,self.dst)]
        prior = hashes()
        with Package.open(self.src) as a, Package.open(self.dst) as b:
            sql = set()
            for p in (a,b):
                p.db.set_trace_callback(lambda s:sql.add(s.split()[0]))
            with patch.object(Volume,'write',self.fail), patch.object(Volume,'publish',self.fail), \
                    patch.object(Package,'verify',self.fail), patch.object(Package,'snapshot',self.fail), \
                    patch.object(Package,'workspace',self.fail), patch.object(b.volume,'read',wraps=b.volume.read) as reads:
                result = self.check(a,b)
                self.assertEqual(reads.call_count,result.estimate.blocks)
            self.assertEqual(result.committed_end,result.file_length)
            self.assertEqual(result.catalog_bytes+result.estimate.catalog_start,result.file_length)
            exact = dict(max_bytes=result.estimate.payload_bytes,max_blocks=result.estimate.blocks,
                         max_length=result.file_length)
            self.assertEqual(self.check(a,b,**exact),result)
            for key,n in exact.items():
                with self.assertRaisesRegex(ValueError,'limit'):
                    self.check(a,b,**(exact | {key:n-1}))
            self.assertEqual(sql,{'SELECT','PRAGMA'})
            self.assertTrue(all(not p.db.in_transaction and p.db.total_changes==0 for p in (a,b)))
            self.assertEqual(b.verify(expected=self.head),a.verify(expected=self.head))
            self.assertEqual(b.resolve('one',at=self.old).read(0,8),b'old data')
        self.assertEqual(prior,hashes())

    def test_empty_same_alignment(self):
        path = self.src.parent/'empty'
        target = self.src.parent/'new'
        with Package.create(path,package_id='test',alignment=65536) as p:
            p.snapshot(target)
        with Package.open(path) as a, Package.open(target) as b:
            f = self.check(a,b,expected_head=a.head,max_blocks=0,max_bytes=0,
                           max_length=target.stat().st_size,alignment=65536)
            self.assertEqual(f.estimate.placements,())
            self.assertEqual(f.estimate.catalog_start,131072)

    def test_suffix_and_corrupt_retired_leaf(self):
        with self.dst.open('ab') as f:
            f.write(b'x')
        with Package.open(self.src) as a, Package.open(self.dst) as b:
            with self.assertRaisesRegex(ValueError,'unexpected snapshot length'):
                self.check(a,b,max_length=self.dst.stat().st_size)
            start = next(b.resolve('one',at=self.old).extents())[1]
        with self.dst.open('r+b') as f:
            f.truncate(self.args['max_length'])
            f.seek(start)
            f.write(b'X')
        with Package.open(self.src) as a, Package.open(self.dst) as b:
            with self.assertRaisesRegex(ValueError,'corrupt destination block'):
                self.check(a,b)

    def test_missing_extra_or_wrong_descriptor(self):
        for fault in ('missing','extra','offset','key'):
            with self.subTest(fault=fault), Package.open(self.src) as a, Package.open(self.dst) as b:
                # Fault injection into the disposable extracted catalog only.
                with closing(sqlite3.connect(b.volume.catalog)) as db, db:
                    key,raw = db.execute('SELECT hash,data FROM blocks ORDER BY hash LIMIT 1').fetchone()
                    if fault=='missing':
                        db.execute('DELETE FROM blocks WHERE hash=?',(key,))
                    elif fault=='extra':
                        db.execute('INSERT INTO blocks VALUES(?,?)',('f'*64,raw))
                    elif fault=='key':
                        db.execute('UPDATE blocks SET hash=? WHERE hash=?',('0'*64,key))
                    else:
                        pos,n = SPAN.unpack(raw)
                        db.execute('UPDATE blocks SET data=? WHERE hash=?',(SPAN.pack(pos+4096,n),key))
                with self.assertRaisesRegex(ValueError,'extra snapshot block|extent mismatch'):
                    self.check(a,b)

    def test_physical_match_does_not_verify_history(self):
        with Package.open(self.src) as a, Package.open(self.dst) as b:
            # Change only the extracted test catalog, leaving head and spans intact.
            with closing(sqlite3.connect(b.volume.catalog)) as db, db:
                db.execute("UPDATE revisions SET metadata=? WHERE resource='one'", ('{"changed":true}',))
            self.assertEqual(self.check(a,b).file_length,self.args['max_length'])
            with self.assertRaises(ValueError):
                b.verify(expected=self.head)

    def test_identity_and_scope(self):
        with Package.open(self.src) as a, Package.open(self.dst) as b:
            for opts in (dict(expected_head=self.old),dict(expected_package='wrong'),dict(alignment=65536),
                         dict(alignment=True),dict(max_length=True),dict(max_length=2**63)):
                with self.assertRaises(ValueError):
                    self.check(a,b,**opts)
            with self.assertRaisesRegex(ValueError,'distinct'):
                self.check(a,a)
            with patch.object(b.volume,'provider',object()), self.assertRaisesRegex(ValueError,'local aligned'):
                self.check(a,b)
            with Package.open(self.src,writable=True) as writer, self.assertRaisesRegex(ValueError,'read-only'):
                self.check(writer,b)
            with Package.open(self.dst,writable=True) as writer, self.assertRaisesRegex(ValueError,'read-only'):
                self.check(a,writer)
            with self.assertRaisesRegex(ValueError,'fresh snapshot'):
                self.check(b,a,alignment=65536,max_length=self.src.stat().st_size)
            with Package.open(self.dst,blocks=self.fail) as other, self.assertRaisesRegex(ValueError,'local aligned'):
                self.check(a,other)
            b.db.execute('BEGIN')
            with self.assertRaisesRegex(ValueError,'read-only'):
                self.check(a,b)
            self.assertTrue(b.db.in_transaction)
            b.db.rollback()

    def test_stale_source(self):
        self.race(self.src)

    def test_stale_destination(self):
        self.race(self.dst)

    def race(self,path):
        with Package.open(self.src) as a, Package.open(self.dst) as b:
            read = b.volume.read
            def advance(raw):
                if not getattr(advance,'done',False):
                    advance.done = True
                    with Package.open(path,writable=True) as p:
                        with p.workspace(expected=p.head) as w:
                            w.put('later',b'new')
                return read(raw)
            with patch.object(b.volume,'read',advance), self.assertRaisesRegex(ValueError,'stale volume'):
                self.check(a,b)
            with self.assertRaisesRegex(ValueError,'stale volume'):
                self.check(a,b)
        with Package.open(self.src) as a, Package.open(self.dst) as b, self.assertRaisesRegex(ValueError,'stale generation'):
            self.check(a,b)

    def test_path_replaced(self):
        with Package.open(self.src) as a, Package.open(self.dst) as b:
            other = self.dst.parent/'replacement'
            other.write_bytes(self.dst.read_bytes())
            os.replace(other,self.dst)
            with self.assertRaisesRegex(ValueError,'replaced'):
                self.check(a,b)
