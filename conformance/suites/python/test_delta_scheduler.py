# SPDX-License-Identifier: MIT
import multiprocessing
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.delta_scheduler import Schedule


def _worker(path, barrier, output):
    schedule = Schedule(path, clock=lambda: 100)
    barrier.wait()
    output.put(schedule.run_due({'job': lambda: True}, lease_ns=10))


class DeltaSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = [100]
        self.path = Path(self.tmp.name) / 'schedule.sqlite'
        self.schedule = Schedule(self.path, clock=lambda: self.now[0])

    def test_persists_and_skips_missed_intervals(self):
        self.schedule.register('job', 10)
        calls = []
        self.now[0] = 135
        self.assertEqual(
            self.schedule.run_due({'job': lambda: calls.append(1) or True}, lease_ns=5), {'job': True}
        )
        self.assertEqual(self.schedule.run_due({'job': lambda: calls.append(1) or True}, lease_ns=5), {})
        self.assertEqual(len(calls), 1)
        self.now[0] = 145
        self.assertEqual(
            Schedule(self.path, clock=lambda: self.now[0]).run_due({'job': lambda: False}, lease_ns=5),
            {'job': True},
        )

    def test_exception_is_failure_and_schedule_continues(self):
        self.schedule.register('bad', 10)

        def fail():
            raise RuntimeError('handler failed')

        self.assertEqual(self.schedule.run_due({'bad': fail}, lease_ns=5), {'bad': False})
        self.now[0] = 110
        self.assertEqual(self.schedule.run_due({'bad': lambda: True}, lease_ns=5), {'bad': True})

    def test_expired_claim_cannot_clear_newer_claim(self):
        self.schedule.register('job', 10)
        stale = self.schedule._connect()
        token = 'old'
        stale.execute('UPDATE schedule SET claim=?, claim_until_ns=? WHERE name=?', (token, 105, 'job'))
        self.now[0] = 106
        self.assertEqual(self.schedule.run_due({'job': lambda: True}, lease_ns=20), {'job': True})
        self.assertIsNone(stale.execute('SELECT claim FROM schedule WHERE name=?', ('job',)).fetchone()[0])
        stale.close()

    def test_process_contention_only_runs_once(self):
        self.schedule.register('job', 100)
        ctx = multiprocessing.get_context('fork')
        barrier = ctx.Barrier(2)
        output = ctx.Queue()
        workers = [ctx.Process(target=_worker, args=(str(self.path), barrier, output)) for _ in range(2)]
        for worker in workers:
            worker.start()
        results = [output.get(timeout=10) for _ in workers]
        for worker in workers:
            worker.join(10)
            self.assertEqual(worker.exitcode, 0)
        self.assertEqual(sum('job' in result for result in results), 1)

    def test_crash_reclaims_before_next_interval(self):
        self.schedule.register('long', 1000)

        def interrupted():
            raise SystemExit

        with self.assertRaises(SystemExit):
            self.schedule.run_due({'long': interrupted}, lease_ns=10)
        self.now[0] = 109
        self.assertEqual(self.schedule.run_due({'long': self.fail}, lease_ns=10), {})
        self.now[0] = 110
        self.assertEqual(self.schedule.run_due({'long': lambda: None}, lease_ns=10), {'long': True})

    def test_late_worker_cannot_advance_reclaimed_job(self):
        self.schedule.register('job', 100)

        def late():
            self.now[0] = 110
            self.assertEqual(self.schedule.run_due({'job': lambda: None}, lease_ns=10), {'job': True})
            self.now[0] = 200

        self.assertEqual(self.schedule.run_due({'job': late}, lease_ns=10), {'job': False})
        self.assertEqual(self.schedule.run_due({'job': lambda: None}, lease_ns=10), {'job': True})
