# SPDX-License-Identifier: MIT
from contextlib import closing
from dataclasses import replace
import os
import sqlite3
import unittest
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_file_ceiling as files
from ozma_sdk.ozmapack_file_growth import measure_file_growth
from ozma_sdk.ozmapack_verified_cache import compare_verified_cache_edits
import test_ozmapack_verified_edits as fixture


class FileCeilingTests(unittest.TestCase):
    def setUp(self):
        f = fixture.VerifiedEdits()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.source, self.opts = f.source, f.opts
        evidence = []
        lengths = []
        blocks = catalogs = payload = rows = 0
        for i,v in enumerate(self.opts['previews'][0]):
            path = self.source.path.parent/f'aligned-{i}'
            v.pack.snapshot(path, alignment=4096)
            p = self.enterContext(Package.open(path))
            with Package.open(v.pack.path) as compact:
                self.assertEqual(p.verify(expected=p.head),compact.verify(expected=p.head))
            p.db.execute('PRAGMA query_only=ON')
            g = measure_file_growth(p,p.id,expected_head=p.head,previous=(),max_blocks=64,max_catalog_bytes=1<<20)
            evidence.append(files.AlignedEvidence(p,(g.point,)))
            lengths.append(g.file_length)
            blocks += p.db.execute('SELECT count(*) FROM blocks').fetchone()[0]
            payload += g.retained_bytes
            catalogs += g.point.length
            for t in ('package','generations','changes','revisions','relations'):
                rows += p.db.execute(f'SELECT count(*) FROM {t}').fetchone()[0]
        self.assertEqual(lengths[0],lengths[1])
        self.rule = files.FileCeiling(4096,lengths[0],tuple(evidence),2,catalogs,blocks,payload,rows)
        self.opts.update(file_ceiling=self.rule,confirm=lambda c,t,v,s,e: s==(1,) and e.pack.head==t.manifest.tip)

    def compare(self, **kw):
        return compare_verified_cache_edits(self.source,**(self.opts | kw))

    def test_unpublished_tail_then_unchanged_workspace(self):
        item = self.rule.evidence[0]
        p = item.pack
        sync = os.fsync
        with Package.open(p.path, writable=True) as writer:
            def interrupt(fd):
                sync(fd)
                if fd == writer.volume.file.fileno():
                    raise OSError('after catalog sync')
            with patch.object(os, 'fsync', interrupt), self.assertRaisesRegex(OSError, 'after catalog sync'):
                with writer.workspace(expected=p.head) as w:
                    w.put('unpublished', b'tail')
        size = p.path.stat().st_size
        self.assertGreater(size, self.rule.max_length)
        stale = self.compare().rows[0]
        self.assertEqual(stale.excluded_by, ('file_length',))
        self.assertEqual(stale.growth.suffix, size - self.rule.max_length)
        self.assertEqual(self.compare(file_ceiling=replace(self.rule, max_length=size)).rows[0].excluded_by, ())
        with Package.open(p.path, writable=True) as writer:
            with self.assertRaisesRegex(ValueError, 'unchanged binding'), writer.workspace(expected=p.head) as w:
                w.put('x', b'odd')
        current = self.compare().rows[0]
        self.assertEqual((current.growth.point, current.axes), (stale.growth.point, stale.axes))
        self.assertEqual((current.growth.suffix, current.growth.file_length, current.excluded_by),
                         (0, self.rule.max_length, ()))


    def test_exact_limits_and_ties(self):
        with patch.object(files,'measure_file_growth',wraps=files.measure_file_growth) as calls:
            r = self.compare()
        self.assertEqual(calls.call_count,2)
        self.assertEqual(r.ties,(r.rows,))
        self.assertTrue(all(len(x.axes)==9 and x.growth.file_length==self.rule.max_length for x in r.rows))
        low = self.compare(file_ceiling=replace(self.rule,max_length=self.rule.max_length-1),max_edit_bytes=0)
        self.assertEqual((low.outcome,low.ties,low.frontier),('infeasible',(),()))
        self.assertTrue(all(x.excluded_by==('edit','file_length') for x in low.rows))
        for k in ('max_points','max_blocks','max_payload_bytes','max_rows','max_catalog_bytes'):
            with self.subTest(k=k):
                short = self.compare(file_ceiling=replace(self.rule,**{k:getattr(self.rule,k)-1}))
                self.assertEqual((short.outcome,short.rows,short.ties,short.frontier),('incomplete',(),(),()))
                with self.assertRaises(ValueError):
                    self.compare(file_ceiling=replace(self.rule,**{k:True}))

    def test_binding_grants_and_missing(self):
        a,b = self.rule.evidence
        for group in ((a,), (replace(a,points=()),b)):
            r = self.compare(file_ceiling=replace(self.rule,evidence=group))
            self.assertEqual((r.outcome,r.rows),('incomplete',()))
        for rule in (replace(self.rule,alignment=65536),replace(self.rule,evidence=(b,a)),
                     replace(self.rule,evidence=(replace(a,points=b.points),b)),
                     replace(self.rule,evidence=(123,b)),replace(self.rule,max_length=True)):
            with self.assertRaises(ValueError):
                self.compare(file_ceiling=rule)
        for n in (1,8):
            answers = iter([True]*(n-1)+[False])
            with self.assertRaises(PermissionError):
                self.compare(file_ceiling=replace(self.rule,max_length=0),confirm=lambda *_: next(answers))
        with self.assertRaises(TypeError):
            self.compare(file_lengths=(1,2))

    def test_same_head_logical_mismatch(self):
        p = self.rule.evidence[0].pack
        with closing(sqlite3.connect(p.volume.catalog)) as db, db:
            db.execute("UPDATE revisions SET metadata='{} ' WHERE resource='x'")
        with self.assertRaisesRegex(ValueError,'aligned history mismatch'):
            self.compare()

    def test_nonlocal_writable_and_stale_publication(self):
        a,b = self.rule.evidence
        with patch.object(a.pack.volume,'provider',object()), self.assertRaisesRegex(ValueError,'aligned reader'):
            self.compare()
        with Package.open(a.pack.path,writable=True) as w:
            wrong = replace(self.rule,evidence=(replace(a,pack=w),b))
            with self.assertRaisesRegex(ValueError,'aligned reader'):
                self.compare(file_ceiling=wrong)
            with w.workspace(expected=w.head) as tx:
                tx.put('more',b'new')
        with self.assertRaisesRegex(ValueError,'stale'):
            self.compare()

    def test_changed_leaf_even_on_excluded_volume(self):
        p = self.rule.evidence[1].pack
        pos = next(p.resolve('x').extents())[1]
        with p.path.open('r+b') as f:
            f.seek(pos)
            f.write(b'!')
        with self.assertRaisesRegex(ValueError,'corrupt block'):
            self.compare(max_final=0)

    def test_last_confirmation_drift(self):
        calls = []
        def confirm(c,t,v,s,e):
            calls.append(t)
            if len(calls)==8:
                with e.pack.path.open('ab') as f:
                    f.write(b'x')
            return True
        with self.assertRaisesRegex(ValueError,'changed'):
            self.compare(confirm=confirm)

    def test_path_replacement_and_suffix(self):
        p = self.rule.evidence[0].pack
        with p.path.open('ab') as f:
            f.write(b'x')
        r = self.compare()
        self.assertEqual(r.rows[0].growth.suffix,1)
        self.assertEqual(r.rows[0].excluded_by,('file_length',))
        self.assertEqual(r.frontier,(r.rows[1],r.rows[3]))
        other = p.path.parent/'other'
        other.write_bytes(p.path.read_bytes())
        os.replace(other,p.path)
        with self.assertRaisesRegex(ValueError,'replaced'):
            self.compare()
