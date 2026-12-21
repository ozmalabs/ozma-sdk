# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.delta_dispatch import Dispatch
from ozma_sdk.delta_lease import Leases


class DeltaDispatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'dispatch.db'
        self.now = [100]
        self.leases = Leases(self.path, clock=lambda: self.now[0])
        self.recipe = {
            'schema': 'org.ozma.delta-workflow/1',
            'run': 'r',
            'nodes': {
                'a': {'scope': 'target-a', 'parents': [], 'forward': 'put-a', 'compensate': 'undo-a'},
                'b': {'scope': 'target-b', 'parents': ['a'], 'forward': 'put-b', 'compensate': 'undo-b'},
            },
        }

    def test_two_authorities_and_snapshot(self):
        dispatch = Dispatch(self.path, self.recipe, self.leases, owner='one', ttl_ns=10)
        self.recipe['nodes']['a']['scope'] = 'mutated'
        second = Dispatch(self.path, dispatch.recipe, self.leases, owner='two', ttl_ns=10)
        seen = []
        state = second.run(
            {n: lambda scope, lease, op=n: seen.append((op, scope)) or True for n in ('put-a', 'put-b')}
        )
        self.assertEqual(state, {'a': 'succeeded', 'b': 'succeeded'})
        self.assertEqual(seen, [('put-a', 'target-a'), ('put-b', 'target-b')])
        self.assertEqual(dispatch.status(), state)

    def test_expired_lease_leaves_effect_uncertain(self):
        dispatch = Dispatch(self.path, self.recipe, self.leases, owner='one', ttl_ns=5)

        def expires_during_effect(operation, lease):
            self.now[0] += 5
            return True

        with self.assertRaises(ValueError):
            dispatch.run({'put-a': expires_during_effect, 'put-b': lambda op, lease: True})
        self.assertEqual(dispatch.status()['a'], 'running')
        self.assertEqual(dispatch.reconcile('a', False)['a'], 'failed')

    def test_changed_recipe_binding_is_rejected_across_restart(self):
        Dispatch(self.path, self.recipe, self.leases, owner='one', ttl_ns=10)
        changed = {
            'schema': self.recipe['schema'],
            'run': 'r',
            'nodes': {
                'a': {'scope': 'other', 'parents': [], 'forward': 'put-a', 'compensate': 'undo-a'},
                'b': {'scope': 'target-b', 'parents': ['a'], 'forward': 'put-b', 'compensate': 'undo-b'},
            },
        }
        with self.assertRaises(ValueError):
            Dispatch(self.path, changed, self.leases, owner='two', ttl_ns=10)

    def test_competing_worker_cannot_run_or_reconcile_active_effect(self):
        first = Dispatch(self.path, self.recipe, self.leases, owner='one', ttl_ns=10)
        second = Dispatch(self.path, self.recipe, self.leases, owner='two', ttl_ns=10)

        def active(scope, lease):
            with self.assertRaises(BlockingIOError):
                second.run({'put-a': self.fail, 'put-b': self.fail})
            with self.assertRaises(BlockingIOError):
                second.reconcile('a', False)
            return self.leases.check(lease)

        first.run({'put-a': active, 'put-b': active})
        self.assertEqual(set(second.run({'put-a': self.fail, 'put-b': self.fail}).values()), {'succeeded'})

    def test_compensation_uses_compensation_operation(self):
        dispatch = Dispatch(self.path, self.recipe, self.leases, owner='one', ttl_ns=10)
        dispatch.run({n: lambda op, lease: True for n in ('put-a', 'put-b')})
        seen = []
        state = dispatch.compensate(
            {
                n: lambda scope, lease, op=n: seen.append((op, lease.scope)) or True
                for n in ('undo-a', 'undo-b')
            }
        )
        self.assertEqual(state, {'a': 'compensated', 'b': 'compensated'})
        self.assertEqual(seen, [('undo-b', 'target-b'), ('undo-a', 'target-a')])


if __name__ == '__main__':
    unittest.main()
