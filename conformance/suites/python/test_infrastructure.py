# SPDX-License-Identifier: MIT
import runpy
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from ozma_sdk.ozma_delta import DeploymentPolicy, Infrastructure, change_ir


class InfrastructureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'journal'
        self.log = Infrastructure(self.path, 'cluster:test')
        self.actual = {'a': None, 'b': 'old'}
        self.plan = self.log.plan('git:example', b'plan', {'a': 'ready', 'b': None}, self.actual.copy)

    def apply(self, execute):
        return self.log.apply(self.plan, b'plan', actor='operator', execute=execute, observe=self.actual.copy)

    def test_partial_and_replay(self):
        def partial(data):
            self.assertEqual(data, b'plan')
            self.assertEqual(self.log.history()['native']['events'][-1]['kind'], 'started')
            self.actual['a'] = 'ready'
            return 1

        outcome = self.apply(partial)
        self.assertFalse(outcome['converged'])
        self.assertEqual(outcome['resources']['a']['status'], 'matched')
        self.assertEqual(outcome['resources']['b']['status'], 'drifted')
        with self.assertRaises(ValueError):
            self.apply(partial)
        history = Infrastructure(self.path, 'cluster:test').history()
        history['native']['events'][-1]['exit'] = 0
        with self.assertRaises(ValueError):
            change_ir.validate(history)

    def test_preconditions(self):
        with self.assertRaises(ValueError):
            self.log.apply(self.plan, b'other', actor='operator', execute=self.fail, observe=self.actual.copy)
        self.actual['a'] = 'unexpected'
        with self.assertRaises(ValueError):
            self.apply(self.fail)

    def test_interrupted_attempt_requires_reconciliation(self):
        attempt = self.log._append({'kind': 'started', 'actor': 'operator', 'plan': self.plan}, 1)
        reopened = Infrastructure(self.path, 'cluster:test')
        with self.assertRaises(ValueError):
            reopened.plan('other', b'plan', self.actual, self.actual.copy)
        self.actual.update(a='ready', b=None)
        result = reopened.reconcile_interrupted(attempt, self.actual.copy)
        self.assertIsNone(result['exit'])
        self.assertTrue(result['converged'])

    def test_zero_exit_without_effect(self):
        self.assertFalse(self.apply(lambda _: 0)['converged'])

    def test_protected(self):
        policy = DeploymentPolicy(
            'safe/1',
            lambda op, actor, plan: actor in ('alice', 'bob'),
            lambda plan, actual: actual['a'] == 'ready',
        )
        journal = Infrastructure(self.path, 'protected', policy=policy)
        point = journal.plan('ref', b'create', {'a': 'ready', 'b': None}, self.actual.copy)
        with self.assertRaises(PermissionError):
            journal.approve(point, reviewer='unknown')
        approval = journal.approve(point, reviewer='alice')

        def run(target, actor):
            return target.apply(
                approval, b'create', actor=actor, execute=lambda _: 0, observe=self.actual.copy
            )

        with self.assertRaises(PermissionError):
            run(Infrastructure(self.path, 'protected'), 'bob')
        with self.assertRaises(ValueError):
            run(journal, 'alice')
        with self.assertRaises(PermissionError):
            run(journal, 'unknown')
        self.assertFalse(run(journal, 'bob')['verified'])
        stop = threading.Event()
        monitor = journal.monitor(self.actual.copy, stop=stop, interval=0.001)
        self.actual['a'] = 'ready'
        check = next(monitor)
        self.assertTrue(check['verified'])
        self.assertFalse(check['converged'])
        self.actual.clear()
        self.assertIsNone(next(monitor)['verified'])
        stop.set()
        self.assertEqual(list(monitor), [])
        self.assertEqual(len(journal.feed()), 6)

    def test_exclusion_and_uncertain_recovery(self):
        def execute(_):
            point = self.log.feed()[-1]['point']
            with self.assertRaises(BlockingIOError):
                self.log.reconcile_interrupted(point, self.actual.copy)
            raise TimeoutError

        with self.assertRaises(TimeoutError):
            self.apply(execute)
        event = self.log.feed()[-1]['event']
        self.assertEqual(event['kind'], 'uncertain')
        with self.assertRaises(ValueError):
            self.log.plan('other', b'p', self.actual, self.actual.copy)
        self.log.reconcile_interrupted(event['attempt'], self.actual.copy)
        with self.assertRaises(ValueError):
            self.log.plan(
                'other', b'p', {'a': 'wrong', 'b': None}, self.actual.copy, compensates=event['attempt']
            )

    def test_missing_observation(self):
        def fail(_):
            self.actual.clear()
            raise TimeoutError

        with self.assertRaises(TimeoutError):
            self.apply(fail)
        event = self.log.history()['native']['events'][-1]
        self.assertIsNone(event['exit'])
        self.assertIsNone(event['observed'])

    @unittest.skipUnless(shutil.which('terraform') and shutil.which('mkdir'), 'requires Terraform and mkdir')
    def test_real_apply(self):
        demo = Path(__file__).resolve().parents[3] / 'examples/infrastructure/run.py'
        result = runpy.run_path(str(demo))['demo']()
        self.assertTrue(result['apply']['converged'])
        self.assertFalse(result['later']['converged'])
        self.assertFalse(result['later']['verified'])
        self.assertTrue(result['restored']['verified'])
        self.assertTrue(result['compensation']['converged'])
        self.assertEqual(len(result['history']['changes']), 10)
