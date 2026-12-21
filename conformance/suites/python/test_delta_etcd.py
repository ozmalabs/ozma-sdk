# SPDX-License-Identifier: MIT
import base64
import json
import unittest
from unittest.mock import patch

from ozma_sdk.delta_etcd import EtcdLeases


class Response:
    def __init__(self, value):
        self.value = json.dumps(value).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self, size=-1):
        return self.value[:size]


class EtcdLeaseTests(unittest.TestCase):
    def test_acquire_check_release_uses_revision_and_atomic_compares(self):
        client = EtcdLeases('http://127.0.0.1:2379')
        calls = []

        def request(req, timeout):
            path = req.full_url.rsplit('/', 1)[-1]
            payload = json.loads(req.data)
            calls.append((path, payload))
            if path == 'grant':
                return Response({'ID': '12', 'TTL': '3'})
            if path == 'txn':
                return Response({'succeeded': True, 'header': {'revision': '44'}})
            if path == 'range':
                value = base64.b64encode(
                    json.dumps({'owner': 'alice', 'token': lease.token}).encode()
                ).decode()
                return Response(
                    {
                        'kvs': [
                            {
                                'value': value,
                                'create_revision': str(lease.fence),
                                'lease': '12',
                                'mod_revision': '44',
                            }
                        ]
                    }
                )
            self.fail(path)

        with patch.object(client._opener, 'open', side_effect=request):
            # Build token from the put payload so the mocked range returns the acquired value.
            original = client._post

            def post(path, payload):
                nonlocal lease
                result = original(path, payload)
                if path == '/v3/kv/txn' and payload.get('success') and 'request_put' in payload['success'][0]:
                    lease = type(
                        'L',
                        (),
                        {
                            'token': json.loads(
                                base64.b64decode(payload['success'][0]['request_put']['value'])
                            )['token'],
                            'fence': 44,
                        },
                    )()
                return result

            with patch.object(client, '_post', side_effect=post):
                lease = client.acquire('x', 'alice', 3_000_000_000)
                self.assertTrue(client.check(lease))
                client.release(lease)
        self.assertEqual(calls[0][0], 'grant')
        self.assertEqual(calls[1][1]['compare'][0]['target'], 'VERSION')
        self.assertEqual(calls[-1][1]['compare'][0]['target'], 'CREATE')
        self.assertEqual(calls[-1][1]['compare'][1]['target'], 'VALUE')

    def test_http_non_loopback_rejected_and_renew_ttl_validation(self):
        with self.assertRaises(ValueError):
            EtcdLeases('https://example.org', timeout=float('nan'))
        with self.assertRaises(ValueError):
            EtcdLeases('http://example.com:2379')
        client = EtcdLeases('http://localhost:2379')
        with self.assertRaises(ValueError):
            client.renew(None, 0)

    def test_ambiguous_claim_revokes_grant(self):
        client = EtcdLeases('http://127.0.0.1:2379')
        with (
            patch.object(client, '_post', side_effect=[{'ID': '12', 'TTL': '5'}, TimeoutError(), {}]) as post,
            self.assertRaises(TimeoutError),
        ):
            client.acquire('scope', 'owner', 1000)
        post.assert_called_with('/v3/lease/revoke', {'ID': '12'})

    def test_no_ambiguous_retry(self):
        with self.assertRaises(ValueError):
            EtcdLeases(['https://example.org', 'http://localhost'])
        client = EtcdLeases(['http://localhost:1', 'http://localhost:2'])
        for path in ('/v3/lease/keepalive', '/v3/kv/txn'):
            with (
                patch.object(client._opener, 'open', side_effect=TimeoutError) as request,
                self.assertRaises(TimeoutError),
            ):
                client._post(path, {})
            self.assertEqual(request.call_count, 1)


if __name__ == '__main__':
    unittest.main()
