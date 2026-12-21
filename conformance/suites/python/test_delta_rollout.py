# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from ozma_sdk.ozma_delta import (
    DeploymentPolicy,
    Infrastructure,
    Leases,
    Ledger,
    Operations,
    ReplicaFloor,
)


class ReplicaFloorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.now = 100
        self.client = Mock()
        self.obj = {
            'apiVersion': 'apps/v1',
            'kind': 'Deployment',
            'metadata': {
                'namespace': 'default',
                'name': 'api',
                'uid': 'u1',
                'resourceVersion': 'v1',
                'generation': 1,
            },
            'spec': {'replicas': 1},
            'status': {'availableReplicas': 1, 'observedGeneration': 1},
        }
        self.client.read.return_value = self.obj
        self.journal = Infrastructure(
            root / 'journal', 'cluster:u1', policy=DeploymentPolicy('test', lambda *_: True, lambda *_: True)
        )
        self.leases = Leases(root / 'leases', clock=lambda: self.now)
        self.ops = Operations(
            Ledger(root / 'ledger'),
            self.leases,
            self.journal,
            obligation='floor/2',
            grace_ns=0,
            max_age_ns=20,
            clock=lambda: self.now,
        )
        self.floor = ReplicaFloor(self.ops, self.client, 'default', 'api', 'u1', 2)

    def test_generation_and_unavailable_observation(self):
        self.obj['metadata']['generation'] = 2
        point = self.floor.sample()
        self.assertEqual(self.ops.status()['status'], 'unknown')
        with self.assertRaises(ValueError):
            self.floor.propose(point)
        self.now += 1
        self.obj['metadata']['uid'] = 'replacement'
        with self.assertRaises(ValueError):
            self.floor.sample()
        self.assertNotEqual(point, self.ops.status()['point'])
        self.assertEqual(self.ops.status()['status'], 'unknown')

    def test_no_scale_if_already_requested(self):
        self.obj['spec']['replicas'] = 2
        point = self.floor.sample()
        self.assertEqual(self.ops.status()['status'], 'violated')
        with self.assertRaises(ValueError):
            self.floor.propose(point)

    def test_changed_version_invalidates_approval(self):
        point = self.floor.sample()
        approval = self.journal.approve(self.floor.propose(point), reviewer='reviewer')
        self.obj['metadata']['resourceVersion'] = 'v2'
        lease = self.leases.acquire('cluster:u1', 'executor', 10)
        with self.assertRaises(ValueError):
            self.floor.apply(point, approval, actor='executor', lease=lease)
        self.client.scale.assert_not_called()

    def test_expiry_between_read_and_patch(self):
        point = self.floor.sample()
        approval = self.journal.approve(self.floor.propose(point), reviewer='reviewer')
        lease = self.leases.acquire('cluster:u1', 'executor', 10)

        def scale(*args, before_patch, **kwargs):
            self.now += 10
            before_patch()
            self.fail('expired lease authorized mutation')

        self.client.scale.side_effect = scale
        with self.assertRaisesRegex(ValueError, 'expired'):
            self.floor.apply(point, approval, actor='executor', lease=lease)
        self.assertEqual(self.journal.feed()[-1]['event']['kind'], 'uncertain')
