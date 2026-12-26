# SPDX-License-Identifier: MIT
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmafs import PinnedFile
from ozma_sdk.ozmapack_disk import SPAN, Volume
from ozma_sdk.ozmapack_snapshot_estimate import estimate_aligned_snapshot


LIMITS = dict(max_bytes=128*1024**2, max_blocks=32768, max_catalog_start=2**63-1)


def estimate(p, **overrides):
    opts = dict(expected_head=p.head, alignment=4096, **LIMITS)
    return estimate_aligned_snapshot(p, p.id, **(opts | overrides))


class SnapshotEstimateTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory()))/'pack'
        with Package.create(self.path, alignment=65536) as p:
            with p.workspace(expected=p.head) as w:
                for name in ('a','b'):
                    w.put(name,b'a'*131072+b'end')
                w.put('old',b'old')
            self.old = p.head
            with p.workspace(expected=p.head) as w:
                w.retire('old')

    def test_order_history_bounds_and_no_writes(self):
        before = sha256(self.path.read_bytes()).digest()
        with Package.open(self.path) as p:
            for align in (4096,16384,65536,262144):
                with patch.object(Volume,'write',self.fail), patch.object(Volume,'publish',self.fail), \
                        patch.object(p,'snapshot',self.fail), patch.object(p,'workspace',self.fail), \
                        patch.object(p.volume,'read',wraps=p.volume.read) as reads:
                    f = estimate(p,alignment=align)
                    self.assertEqual(reads.call_count,f.blocks)
                self.assertEqual([x.digest for x in f.placements],sorted({x.digest for x in f.placements}))
                self.assertEqual(f.blocks,p.verify()['blocks'])
                self.assertEqual(f.block_end,f.reserved+f.payload_bytes+f.block_gaps)
                self.assertEqual(f.catalog_start,f.block_end+f.catalog_padding)
                exact = dict(max_bytes=f.payload_bytes,max_blocks=f.blocks,max_catalog_start=f.catalog_start)
                self.assertEqual(f,estimate(p,alignment=align,**exact))
                for field,n in exact.items():
                    with patch.object(p.volume,'read',wraps=p.volume.read) as reads, self.assertRaisesRegex(ValueError,'limit'):
                        estimate(p,alignment=align,**(exact | {field:n-1}))
                    self.assertLess(reads.call_count,f.blocks)
                dst = self.path.parent/str(align)
                p.snapshot(dst,alignment=align)
                with Package.open(dst) as q:
                    self.assertEqual(q.volume.start,f.catalog_start)
                    self.assertEqual(q.resolve('old',at=self.old).read(0,3),b'old')
                    actual = [(k,*SPAN.unpack(raw)) for k,raw in q.db.execute('SELECT hash,data FROM blocks ORDER BY hash')]
                    self.assertEqual(actual,[(x.digest,x.start,x.length) for x in f.placements])
        self.assertEqual(before,sha256(self.path.read_bytes()).digest())

    def test_empty_and_invalid(self):
        with Package.create(self.path.parent/'empty',alignment=4096) as p:
            f = estimate(p,alignment=262144,max_bytes=0,max_blocks=0,max_catalog_start=262144)
            self.assertEqual((f.placements,f.block_end,f.catalog_padding,f.catalog_start),((),131072,131072,262144))
            with self.assertRaisesRegex(ValueError,'catalog start limit'):
                estimate(p,alignment=262144,max_catalog_start=262143)
            for k,cap in LIMITS.items():
                for n in (False,-1,cap+1):
                    with self.assertRaises(ValueError):
                        estimate(p,**{k:n})
            for bad in (None,True,4096.0,8193,2048,2**25):
                with self.assertRaisesRegex(ValueError,'alignment'):
                    estimate(p,alignment=bad)
            with self.assertRaisesRegex(ValueError,'wrong package'):
                estimate_aligned_snapshot(p,'other',expected_head=p.head,alignment=4096,**LIMITS)

    def test_providers_transactions_and_stale_heads(self):
        with Package.create(self.path.parent/'compact') as p, self.assertRaisesRegex(ValueError,'local aligned'):
            estimate(p)
        raw = self.path.read_bytes()
        provider = PinnedFile('test',len(raw),lambda pos,n:raw[pos:pos+n])
        with Package.open(provider) as p, patch.object(p.volume,'latest',self.fail), self.assertRaisesRegex(ValueError,'local aligned'):
            estimate(p)
        with Package.open(self.path,blocks=self.fail) as p, self.assertRaisesRegex(ValueError,'local aligned'):
            estimate(p)
        with Package.open(self.path,writable=True) as p:
            with self.assertRaisesRegex(ValueError,'local aligned'), p.workspace(expected=p.head):
                estimate(p)
            with self.assertRaisesRegex(ValueError,'stale generation'):
                estimate(p,expected_head=self.old)
            original = p.volume.read
            def race(desc):
                if not getattr(race,'ran',False):
                    race.ran = True
                    with Package.open(self.path,writable=True) as other:
                        with other.workspace(expected=other.head) as w:
                            w.put('new',b'new')
                return original(desc)
            with patch.object(p.volume,'read',race), self.assertRaisesRegex(ValueError,'stale volume'):
                estimate(p)
            with self.assertRaisesRegex(ValueError,'stale volume'):
                estimate(p)

    def test_corrupt_payload_and_rollback_suffix(self):
        with Package.open(self.path,writable=True) as p:
            f = estimate(p)
            with self.assertRaises(RuntimeError), p.workspace(expected=p.head) as w:
                w.put('suffix',b'suffix')
                raise RuntimeError()
            self.assertEqual(f,estimate(p))
            with patch.object(p.volume,'read',return_value=b'bad'), self.assertRaisesRegex(ValueError,'corrupt'):
                estimate(p)
