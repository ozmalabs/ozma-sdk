# SPDX-License-Identifier: MIT
import json
import unittest
from unittest.mock import patch

from ozma_sdk.delta_kube import Kubernetes, KubernetesError, WatchExpired


class Response:
    status = 200

    def __init__(self, value):
        self.status = 200
        self.value = value if isinstance(value, bytes) else json.dumps(value).encode()

    def read(self, limit):
        return self.value

    def readline(self, limit):
        if len(self.value) >= limit:
            return self.value[:limit]
        line, _, self.value = self.value.partition(b'\n')
        return line + (b'\n' if self.value or line else b'')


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

    def test_watch_events_and_expiration(self):
        event = {'type': 'ADDED', 'object': self.deployment}
        with self.mocked():
            Connection.responses = [Response(json.dumps(event).encode() + b'\n')]
            events = list(self.client.watch('test', 'app', version='7'))
        self.assertEqual(events, [event])
        self.assertEqual(Connection.requests[0][0], 'GET')
        self.assertIn('fieldSelector=metadata.name%3Dapp', Connection.requests[0][1])
        with self.mocked():
            response = Response(b'')
            response.status = 410
            Connection.responses = [response]
            with self.assertRaises(WatchExpired):
                list(self.client.watch('test', 'app', version='gone'))
        with self.mocked():
            status = {'type': 'ERROR', 'object': {'kind': 'Status', 'code': 410}}
            Connection.responses = [Response(json.dumps(status).encode() + b'\n')]
            with self.assertRaises(WatchExpired):
                list(self.client.watch('test', 'app', version='gone'))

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
