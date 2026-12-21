# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.delta_workflow import Workflow


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'workflow.db'

    def test_durable_execution_and_blocked_branches(self):
        recipe = {'a': [], 'b': ['a'], 'c': ['a'], 'd': ['b']}
        w = Workflow(self.path, 'run', recipe)
        calls = []
        state = w.run(
            {
                'a': lambda: calls.append('a') or True,
                'b': lambda: calls.append('b') or False,
                'c': lambda: calls.append('c') or True,
                'd': lambda: calls.append('d') or True,
            }
        )
        self.assertEqual(calls, ['a', 'b', 'c'])
        self.assertEqual(state, {'a': 'succeeded', 'b': 'failed', 'c': 'succeeded', 'd': 'pending'})
        self.assertEqual(Workflow(self.path, 'run', recipe).status(), state)
        with self.assertRaises(ValueError):
            Workflow(self.path, 'run', {'a': []})

    def test_rejects_missing_and_cycles(self):
        with self.assertRaises(ValueError):
            Workflow(self.path, 'missing', {'a': ['x']})
        with self.assertRaises(ValueError):
            Workflow(self.path, 'cycle', {'a': ['b'], 'b': ['a']})

    def test_running_requires_reconciliation(self):
        w = Workflow(self.path, 'run', {'a': [], 'b': ['a']})
        w._set('a', 'running')
        calls = []
        state = w.run({'a': lambda: calls.append('a') or True, 'b': lambda: calls.append('b') or True})
        self.assertEqual(calls, [])
        self.assertEqual(state['a'], 'running')
        w.reconcile('a', True)
        self.assertEqual(
            w.run({'a': lambda: calls.append('a') or True, 'b': lambda: calls.append('b') or True})['b'],
            'succeeded',
        )

    def test_uncertain_reversals(self):
        w = Workflow(self.path, 'r', {'a': [], 'b': ['a'], 'c': ['b']})
        ok = {n: lambda: True for n in w.order}

        def crash():
            raise TimeoutError

        w.compensate(ok)
        with self.assertRaises(TimeoutError):
            w.run({**ok, 'b': crash})
        self.assertEqual(w.run(ok)['b'], 'running')
        w.reconcile('b', True)
        w.run(ok)
        with self.assertRaises(TimeoutError):
            w.compensate({**ok, 'c': crash})
        w.reconcile('c', False)
        self.assertEqual(w.compensate(ok)['a'], 'succeeded')
        w.retry_compensation('c', lambda: True)
        self.assertEqual(set(w.compensate(ok).values()), {'compensated'})

    def test_compensation_stops_at_failed_dependent(self):
        w = Workflow(self.path, 'run', {'a': [], 'b': ['a'], 'c': ['b']})
        w.run({n: lambda: True for n in ('a', 'b', 'c')})
        calls = []
        state = w.compensate(
            {
                'a': lambda: calls.append('a') or True,
                'b': lambda: calls.append('b') or False,
                'c': lambda: calls.append('c') or True,
            }
        )
        self.assertEqual(calls, ['c', 'b'])
        self.assertEqual(state, {'a': 'succeeded', 'b': 'compensation_failed', 'c': 'compensated'})


if __name__ == '__main__':
    unittest.main()
