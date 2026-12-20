# SPDX-License-Identifier: MIT
import importlib.util
import runpy
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.delta_lease import Leases
from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.delta_operations import Operations, deployment_status
from ozma_sdk.infrastructure import DeploymentPolicy, Infrastructure


class OperationsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.now = 10
        policy = DeploymentPolicy(
            'replicas/1',
            lambda op, actor, plan: (op, actor) in {('approve', 'reviewer'), ('apply', 'controller')},
            lambda plan, actual: actual == plan['desired'],
        )
        self.journal = Infrastructure(root / 'infra.db', 'cluster:demo', policy=policy)
        self.ledger = Ledger(root / 'ledger.db')
        self.leases = Leases(root / 'leases.db', clock=lambda: self.now)
        self.ops = Operations(
            self.ledger,
            self.leases,
            self.journal,
            obligation='available/1',
            grace_ns=5,
            max_age_ns=10,
            clock=lambda: self.now,
        )
        self.actual = {'api': '1'}
        self.source = self.ledger.append('git:app', 'release', 'v1')
        self.point = self.ops.observe(self.actual, satisfied=False, parents=[self.source])

    def prepare(self):
        self.now = 15
        plan = self.ops.propose(self.point, b'scale', {'api': '3'}, self.actual.copy)
        approval = self.journal.approve(plan, reviewer='reviewer')
        lease = self.leases.acquire(self.journal.scope, 'controller', 4)
        return {
            'approval': approval,
            'artifact': b'scale',
            'actor': 'controller',
            'lease': lease,
            'observe': self.actual.copy,
        }

    def test_repair(self):
        with self.assertRaises(ValueError):
            self.ops.propose(self.point, b'scale', {'api': '3'}, self.actual.copy)
        params = self.prepare()
        with self.assertRaises(PermissionError):
            self.journal.apply(
                params['approval'], b'scale', actor='controller', execute=self.fail, observe=self.actual.copy
            )

        def execute(data, fence):
            self.assertEqual((data, fence), (b'scale', 1))
            self.actual['api'] = '3'
            return 0

        result = self.ops.repair(self.point, execute=execute, **params)
        self.assertTrue(result['verified'])
        terminal = self.ops.project()
        self.assertEqual(self.ops.project(), terminal)
        self.now = 16
        recovered = self.ops.observe(self.actual, satisfied=True, parents=[terminal])
        self.assertEqual(self.ops.status()['status'], 'healthy')
        self.assertEqual(self.ops.status(at=self.point)['facts'], {'api': '1'})
        self.assertIn(recovered, self.ledger.impact(self.source))
        self.assertEqual(self.ledger.impact(terminal), [recovered])

    def test_stale_or_unknown_blocks_repair(self):
        params = self.prepare()
        self.now = 19
        with self.assertRaises(ValueError):
            self.ops.repair(self.point, execute=self.fail, **params)
        params['lease'] = self.leases.acquire(self.journal.scope, 'controller', 10)
        unknown = self.ops.observe({}, satisfied=None)
        self.assertEqual(self.ops.status()['status'], 'unknown')
        for point in (self.point, unknown):
            with self.assertRaises(ValueError):
                self.ops.repair(point, execute=self.fail, **params)

    def test_deployment_status(self):
        obj = {
            'apiVersion': 'apps/v1',
            'kind': 'Deployment',
            'metadata': {
                'name': 'api',
                'namespace': 'default',
                'uid': 'obj1',
                'generation': 2,
                'resourceVersion': '8',
            },
            'spec': {'replicas': 3},
            'status': {'observedGeneration': 1, 'availableReplicas': 3},
            'secret': 'omit',
        }
        self.assertIsNone(deployment_status(obj)['satisfied'])
        obj['status']['observedGeneration'] = 2
        self.assertTrue(deployment_status(obj)['satisfied'])
        obj['status']['availableReplicas'] = 1
        self.assertFalse(deployment_status(obj)['satisfied'])
        self.assertNotIn('secret', deployment_status(obj))

    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'optional cryptography')
    def test_signed_incident_example(self):
        example = Path(__file__).resolve().parents[3] / 'examples/infrastructure/incident.py'
        with tempfile.TemporaryDirectory() as tmp:
            result = runpy.run_path(str(example))['run'](Path(tmp))
        self.assertEqual(result['before']['status'], 'violated')
        self.assertEqual(result['after']['status'], 'healthy')
        self.assertEqual(result['downstream'][-1], result['signed_point'])

    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'optional cryptography')
    def test_evidence(self):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from ozma_sdk.delta_evidence import attest, verify

        signer = Ed25519PrivateKey.generate()
        record = self.ledger.feed()[-1]
        signature = attest(record, signer)
        self.assertTrue(verify(record, signature, signer.public_key()))
        with self.assertRaises(InvalidSignature):
            verify(record, signature, Ed25519PrivateKey.generate().public_key())
        with self.assertRaises(InvalidSignature):
            verify({**record, 'parents': []}, signature, signer.public_key())
