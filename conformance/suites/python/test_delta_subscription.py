# SPDX-License-Identifier: MIT
import hashlib
import importlib.util
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from ozma_sdk.delta_delivery import Delivery
from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.delta_replica import Replica
from ozma_sdk.delta_subscription import Subscription, pull, serve


@unittest.skipUnless(
    importlib.util.find_spec('cryptography') and shutil.which('openssl'), 'optional signing and TLS'
)
class SubscriptionTests(unittest.TestCase):
    def test_signed_pull(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cert, key = root / 'cert.pem', root / 'cert.key'
        subprocess.run(
            [
                'openssl',
                'req',
                '-x509',
                '-newkey',
                'rsa:2048',
                '-nodes',
                '-days',
                '1',
                '-subj',
                '/CN=localhost',
                '-addext',
                'subjectAltName=IP:127.0.0.1',
                '-keyout',
                key,
                '-out',
                cert,
            ],
            check=True,
            capture_output=True,
        )
        fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.verify_mode = ssl.CERT_REQUIRED
        client = ssl.create_default_context(cafile=cert)
        for ctx in (server, client):
            ctx.load_cert_chain(cert, key)
            ctx.load_verify_locations(cafile=cert)
        source = Ledger(root / 'source')
        secret = source.append('secret', 'policy', 'private')
        first = source.append('visible', 'proposal', 'v1')
        second = source.append('visible', 'approval', 'v2', parents=[first])
        signer = Ed25519PrivateKey.generate()
        subscription = Subscription(source, 'public', ['visible'], signer='host', private_key=signer)

        def endpoint(peer):
            service = serve(('127.0.0.1', 0), subscription, context=server, clients=[peer])
            thread = threading.Thread(target=service.serve_forever, args=(0.05,))
            thread.start()
            self.addCleanup(service.server_close)
            self.addCleanup(thread.join)
            self.addCleanup(service.shutdown)
            return service.server_address

        settings = {
            'context': client,
            'stream': 'public',
            'signer': 'host',
            'public_key': signer.public_key(),
            'limit': 1,
        }

        def reopen():
            return Replica(root / 'replica', 'public', {'host': signer.public_key()})

        with self.assertRaises(PermissionError):
            pull(reopen(), endpoint('0' * 64), **settings)
        address = endpoint(fingerprint)
        now = [1]

        def deliver():
            worker = Delivery(root / 'worker', 'public', clock=lambda: now[0])
            return worker.tick(
                reopen(),
                lambda replica, limit: pull(replica, address, **{**settings, 'limit': limit}),
                limit=1,
            )

        self.assertEqual(deliver(), 1)
        self.assertEqual(reopen().cursor(), first)
        from unittest.mock import patch

        with (
            patch('ozma_sdk.delta_subscription.HTTPSConnection.request', side_effect=ConnectionResetError),
            self.assertRaises(ConnectionResetError),
        ):
            deliver()
        self.assertEqual(deliver(), 0)
        self.assertEqual(reopen().cursor(), first)
        now[0] += 10**9
        self.assertEqual(deliver(), 1)
        self.assertEqual(pull(reopen(), address, **settings), 0)
        self.assertEqual(reopen().cursor(), second)
        self.assertEqual(len(reopen().ledger.feed()), 2)
        with self.assertRaises(ValueError):
            subscription.page(after=secret)
        with self.assertRaises(ValueError):
            pull(reopen(), address, **{**settings, 'stream': 'other'})
        source.append('visible', 'unsafe', 'ref', parents=[secret])
        with self.assertRaises(PermissionError):
            pull(reopen(), address, **settings)
        self.assertEqual(reopen().cursor(), second)
