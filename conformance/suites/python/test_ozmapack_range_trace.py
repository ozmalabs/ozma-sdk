# SPDX-License-Identifier: MIT
import unittest

import test_ozmapack_attempt_range as fixture
from ozma_sdk.ozmapack import CHUNK
from ozma_sdk.ozmapack_attempt_reader import _AttemptBudget
from ozma_sdk.ozmapack_range_trace import _Stop, measure_range_trace
from ozma_sdk.ozmapack_reader import Unavailable


class Trace(unittest.TestCase):
    def setUp(self):
        f = fixture.RangeBudget()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.f = f
        self.opts = dict(demands=((f.pin,0,1),(f.pin,2*CHUNK,5),(f.pin,0,1)),
                         expected_head=f.p.head, authorize=lambda p,k:p == f.pin,
                         select=lambda p,k:f.select(k), authorize_target=lambda p,*args:p == f.pin,
                         readback=lambda p,l,n:f.readback(l,n), max_fetches=3,max_bytes=2*CHUNK,
                         max_range_fetches=3,max_range_bytes=2*CHUNK,
                         max_trace_fetches=7,max_trace_bytes=4*CHUNK+9)

    def measure(self,**kw):
        return measure_range_trace(self.f.p,'test',**(self.opts | kw))

    def test_repeats_and_fallback(self):
        r = self.measure()
        self.assertEqual((r.outcome,r.attempts,r.requested_bytes,r.authority),('complete',7,4*CHUNK+9,'none'))
        self.assertEqual([(s.verified_bytes,s.attempts,s.unavailable) for s in r.samples],[(1,2,0),(5,3,1),(1,2,0)])

    def test_range_refusal_and_trace_shortage_same_observed_work(self):
        failed = self.measure(max_range_fetches=2)
        short = self.measure(max_trace_fetches=4)
        self.assertEqual((failed.outcome,short.outcome),('failed','incomplete'))
        for r in (failed,short):
            self.assertEqual((r.demand_count,len(r.samples),r.attempts,r.requested_bytes),(3,2,4,2*CHUNK+6))
            self.assertEqual(r.unobserved,1)
            self.assertEqual((r.samples[-1].verified_bytes,r.samples[-1].requested_bytes),(None,6))
        self.assertEqual(self.measure(max_trace_bytes=4*CHUNK+8).outcome,'incomplete')
        self.assertEqual(self.measure(max_range_bytes=2*CHUNK-1).outcome,'failed')

    def test_unavailable_is_observed(self):
        def missing(*args):
            raise Unavailable()
        r = self.measure(readback=missing)
        self.assertEqual((r.outcome,len(r.samples),r.attempts,r.requested_bytes),('failed',1,2,2*CHUNK))
        self.assertEqual(r.samples[0].unavailable,2)

    def test_invalid_suffix_preflight(self):
        for change in (dict(demands=self.opts['demands']*43),dict(max_trace_bytes=True),
                       dict(demands=self.opts['demands']+((self.f.pin,2*CHUNK,6),)),
                       dict(expected_head='0'*64),dict(max_trace_fetches=65537)):
            with self.assertRaises(ValueError):
                self.measure(**change)
        self.assertFalse(self.f.calls)

    def test_denial_or_callback_failure_never_becomes_cost(self):
        with self.assertRaises(PermissionError):
            self.measure(authorize=lambda p,k:k != self.f.b)
        self.assertEqual(len(self.f.calls),2)
        for exc in (TimeoutError,ValueError):
            def fail(*args):
                raise exc('range byte limit')
            with self.assertRaises(exc):
                self.measure(readback=fail)
        with self.assertRaises(Unavailable):
            def bad_selection(*args):
                raise Unavailable()
            self.measure(select=bad_selection)

    def test_stop_with_no_transport_is_not_a_verified_zero(self):
        r = self.measure(max_trace_fetches=0)
        self.assertEqual((r.outcome,r.attempts,r.samples[0].verified_bytes,r.unobserved),('incomplete',0,None,2))
        self.assertFalse(self.f.calls)
        self.assertEqual(self.measure().outcome,'complete')

    def test_three_sdk_limits_preserve_value_error_and_messages(self):
        for field,n,message in (('max_bytes',CHUNK,'attempt byte budget exhausted'),
                                ('max_total_fetches',1,'range attempt limit'),
                                ('max_total_bytes',CHUNK,'range byte limit')):
            with self.subTest(field=field), self.assertRaises(ValueError) as caught:
                self.f.run_read(**{field:n})
            self.assertIs(type(caught.exception),_AttemptBudget)
            self.assertEqual(str(caught.exception),message)
            trace_field = field.replace('total','range')
            r = self.measure(**{trace_field:n})
            self.assertEqual((r.outcome,r.samples[-1].outcome,r.attempts),('failed',message,1))

    def test_identical_provider_exceptions_propagate_unchanged(self):
        for callback in ('authorize','select','authorize_target','readback'):
            for message in ('range byte limit','range attempt limit','attempt byte budget exhausted'):
                for error in (ValueError(message),_AttemptBudget(message),_Stop('trace byte limit')):
                    def fail(*args):
                        raise error
                    with self.subTest(callback=callback,error=error), self.assertRaises(type(error)) as caught:
                        self.measure(**{callback:fail})
                    self.assertIs(caught.exception,error)

    def test_nested_reader_budget_is_a_provider_error(self):
        def nested(*args):
            return self.f.run_read(max_total_fetches=0)
        with self.assertRaisesRegex(_AttemptBudget,'range attempt limit'):
            self.measure(readback=nested)
        self.assertFalse(self.f.calls)

    def test_drift_in_trace_recheck_withholds_diagnostics(self):
        from ozma_sdk.ozmapack import Package
        f = self.f
        def target(point,k,l,s):
            if k == f.a and len(f.calls) == 5 and l == 'first':
                with Package.open(f.thin,writable=True) as writer:
                    with writer.workspace(expected=writer.head) as w:
                        w.put('late',b'late')
            return True
        with self.assertRaises(ValueError):
            self.measure(demands=self.opts['demands'][:2],authorize_target=target)
        self.assertEqual(len(f.calls),5)

    def test_prior_grant_revoked_before_each_kind_of_return(self):
        # Two different leaves. The underlying single-range reader cannot
        # see revocation of the first leaf during the second range.
        for change in ({},dict(max_range_fetches=2),dict(max_trace_fetches=4)):
            for kind in ('leaf','first','other'):
                self.f.calls.clear()
                def live():
                    return ('left',3) not in self.f.calls
                def grant(point,k):
                    return kind != 'leaf' or k != self.f.a or live()
                def target(point,k,l,s):
                    return l != kind or live()
                with self.subTest(kind=kind,change=change), self.assertRaisesRegex(PermissionError,'trace'):
                    self.measure(demands=self.opts['demands'][:2],authorize=grant,authorize_target=target,**change)

    def test_failed_and_incomplete_range_recheck_missed_target(self):
        for change in (dict(max_range_fetches=2),dict(max_trace_fetches=4)):
            self.f.calls.clear()
            def target(point,k,l,s):
                return l != 'left' or ('right',3) not in self.f.calls
            with self.assertRaisesRegex(PermissionError,'trace target'):
                self.measure(authorize_target=target,**change)
            self.assertEqual(len(self.f.calls),4)

    def test_final_grants_are_pin_scoped(self):
        from ozma_sdk.ozmapack import Package
        from ozma_sdk.ozmapack_dependencies import Pin
        f = self.f
        with Package.open(f.thin,writable=True) as writer:
            with writer.workspace(expected=writer.head) as w:
                w.put('unrelated',b'late')
            later = Pin(writer.head,'x','native',f.pin.revision)
        def target(point,k,l,s):
            return point != f.pin or len(f.calls) < 4
        with self.assertRaisesRegex(PermissionError,'trace target'):
            self.measure(demands=((f.pin,0,1),(later,0,1)),expected_head=later.generation,
                         authorize=lambda p,k:True,authorize_target=target)
        self.assertEqual(len(f.calls),4)
