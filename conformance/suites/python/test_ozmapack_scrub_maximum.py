# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk import ozmapack_plan_scrub as scrub
from ozma_sdk.ozmapack import CHUNK
from ozma_sdk.ozmapack_reader import Unavailable
import test_ozmapack_exact_large_scrub as fixture


class Maximum(unittest.TestCase):
    def setUp(self):
        f = self.f = fixture.ExactScrub()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.args = f.p,f.p.id,[f.pin]*2,f.entries

    def check(self,**kw):
        return scrub.scrub_plans_maximum(*self.args,**(self.f.opts | kw))

    def test_explicit_ceiling_and_unchanged_prior_cap(self):
        self.assertTrue(self.check(max_reads=97794,max_bytes=97794*CHUNK).all_matched)
        self.f.calls.clear()
        for kw in (dict(max_reads=97795),dict(max_bytes=97794*CHUNK+1),dict(max_reads=True),
                   dict(max_bytes=-1),dict(max_locations=3),dict(max_entries=8192)):
            with self.assertRaises(ValueError):
                self.check(**kw)
        for kw in (dict(max_reads=73729),dict(max_bytes=73728*CHUNK+1)):
            with self.assertRaises(ValueError):
                scrub.scrub_exact_plans_large(*self.args,**(self.f.opts | kw))
        for field in self.f.opts:
            if field.startswith('max_'):
                with self.assertRaises(TypeError):
                    scrub.scrub_plans_maximum(*self.args,**{k:v for k,v in self.f.opts.items() if k!=field})
        self.assertFalse(self.f.calls)

    def test_unchanged_partial_and_missing_stage_evidence(self):
        for kw in ({},dict(max_reads=4),dict(max_bytes=11),dict(max_reads=0),dict(stages={}),
                   dict(stages={'copy':'try-copy'})):
            self.f.calls.clear()
            prior = scrub.scrub_exact_plans_large(*self.args,**(self.f.opts | kw))
            calls = self.f.calls.copy()
            self.f.calls.clear()
            self.assertEqual(self.check(**kw),prior)
            self.assertEqual(self.f.calls,calls)

    def test_revoked_miss_withholds_complete_and_partial(self):
        del self.f.rows['copy']
        for budget in (4,5):
            self.f.calls.clear()
            def target(k,l,s):
                return l != 'copy' or ('a',2) not in self.f.calls
            with self.assertRaisesRegex(PermissionError,'revoked'):
                self.check(max_reads=budget,authorize_target=target)
            self.assertEqual(len(self.f.calls),budget)

    def test_source_revocation_and_transport(self):
        def missing(k,n):
            raise Unavailable()
        grants = iter((True,True,False))
        with self.assertRaises(PermissionError):
            self.check(original=missing,authorize=lambda k:next(grants))
        def fail(*args):
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            self.check(readback=fail)
        with self.assertRaises(PermissionError):
            self.check(authorize_target=lambda k,l,s:False)
