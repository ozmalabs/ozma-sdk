# SPDX-License-Identifier: MIT
import json
import unittest
from unittest.mock import patch

from ozma_sdk.delta_kube import Kubernetes, KubernetesError


class Response:
    status = 200

    def __init__(self, value):
        self.value = json.dumps(value).encode()

    def read(self, limit):
        return self.value


class Connection:
    responses: list
    requests: list

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs

    def request(self, method, path, body=None, headers=None):
        self.requests.append((method, path, body, headers))

    def getresponse(self):
        return self.responses.pop(0)

    def close(self):
        pass


class DeltaKubeTests(unittest.TestCase):
    def setUp(self):
        self.client = Kubernetes('https://kube.example')
        self.deployment = {
            'apiVersion': 'apps/v1',
            'kind': 'Deployment',
            'metadata': {
                'namespace': 'test',
                'name': 'app',
                'uid': 'u1',
                'resourceVersion': '7',
                'annotations': {'keep': 'yes'},
            },
            'spec': {'replicas': 1},
        }
        Connection.requests = []

    def mocked(self, *values):
        Connection.responses = [Response(v) for v in values]
        return patch('ozma_sdk.delta_kube.http.client.HTTPSConnection', Connection)

    def test_read_and_conditional_scale(self):
        with self.mocked(self.deployment, self.deployment):
            self.assertEqual(self.client.read('test', 'app'), self.deployment)
        scaled = {
            **self.deployment,
            'metadata': {
                **self.deployment['metadata'],
                'annotations': {'keep': 'yes', 'ozma.dev/fence': '8'},
            },
            'spec': {'replicas': 3},
        }
        with self.mocked(self.deployment, scaled):
            result = self.client.scale('test', 'app', uid='u1', version='7', replicas=3, fence=8)
        self.assertEqual(result, scaled)
        method, path, body, _ = Connection.requests[-1]
        self.assertEqual((method, path), ('PATCH', '/apis/apps/v1/namespaces/test/deployments/app'))
        self.assertEqual(
            json.loads(body),
            [
                {'op': 'test', 'path': '/metadata/uid', 'value': 'u1'},
                {'op': 'test', 'path': '/metadata/resourceVersion', 'value': '7'},
                {'op': 'add', 'path': '/spec/replicas', 'value': 3},
                {'op': 'add', 'path': '/metadata/annotations/ozma.dev~1fence', 'value': '8'},
            ],
        )

    def test_stale_and_nonincreasing_fence_rejected_without_patch(self):
        stale = dict(self.deployment, metadata=dict(self.deployment['metadata'], uid='other'))
        with self.mocked(stale), self.assertRaises(KubernetesError):
            self.client.scale('test', 'app', uid='u1', version='7', replicas=1, fence=2)
        prior = dict(
            self.deployment, metadata=dict(self.deployment['metadata'], annotations={'ozma.dev/fence': '8'})
        )
        with self.mocked(prior), self.assertRaises(KubernetesError):
            self.client.scale('test', 'app', uid='u1', version='7', replicas=1, fence=8)
        self.assertEqual(len(Connection.requests), 2)

    def test_strict_inputs_and_read_identity(self):
        for kwargs in ({'replicas': True}, {'fence': True}):
            values = {'replicas': 1, 'fence': 1, **kwargs}
            with self.assertRaises(ValueError):
                self.client.scale('test', 'app', uid='u1', version='7', **values)
        wrong = {**self.deployment, 'metadata': {**self.deployment['metadata'], 'name': 'wrong'}}
        with self.mocked(wrong), self.assertRaises(KubernetesError):
            self.client.read('test', 'app')
        with self.assertRaises(ValueError):
            self.client.read('../test', 'app')

    def test_guard_and_invalid_response(self):
        args = {'uid': 'u1', 'version': '7', 'replicas': 2, 'fence': 9}
        with self.mocked(self.deployment), self.assertRaises(PermissionError):
            self.client.scale('test', 'app', **args, before_patch=lambda: False)
        self.assertEqual(len(Connection.requests), 1)
        with (
            self.mocked(self.deployment, {**self.deployment, 'spec': None}),
            self.assertRaises(KubernetesError),
        ):
            self.client.scale('test', 'app', **args)
