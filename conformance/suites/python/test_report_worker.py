# SPDX-License-Identifier: MIT
import hashlib
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ozma_sdk.report_worker import RemoteSQL, Worker
from ozma_sdk.warehouse import Query, Table, Warehouse


@unittest.skipUnless(shutil.which('openssl'), 'requires OpenSSL CLI')
class RemoteReports(unittest.TestCase):
    def test_two_endpoints(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        cert, key = root / 'test.pem', root / 'test.key'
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
        tls = {'cert': cert, 'key': key, 'ca': cert}
        client = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()

        def endpoint(fingerprint):
            worker = Worker(('127.0.0.1', 0), clients=[fingerprint], **tls)
            thread = threading.Thread(target=worker.serve_forever, args=(0.05,))
            thread.start()
            self.addCleanup(worker.server_close)
            self.addCleanup(thread.join)
            self.addCleanup(worker.shutdown)
            return worker.server_address

        remote = RemoteSQL([endpoint(client), endpoint(client)], **tls)
        wh = Warehouse({'items': Table('items:1', ('id', 'body'), ((1, b'\xff'), (2, b'\x00')))})
        steps = {
            'numbers': Query(('items',), 'SELECT id FROM items WHERE id>:n', {'n': 0}),
            'payloads': Query(('items',), 'SELECT id,body FROM items'),
            'joined': Query(
                ('numbers', 'payloads'), 'SELECT id,body FROM numbers JOIN payloads USING(id) ORDER BY id'
            ),
        }
        expected = wh.run(steps, outputs=['joined'])
        with ThreadPoolExecutor(2) as pool:
            result = wh.run(steps, outputs=['joined'], executor=pool, execute=remote)
            self.assertEqual(result.manifest, expected.manifest)
            self.assertEqual(result.tables, expected.tables)
        denied = RemoteSQL([endpoint('0' * 64)], **tls)
        with self.assertRaisesRegex(ValueError, '403'):
            denied({}, 'SELECT 1 AS n')
        with self.assertRaisesRegex(ValueError, '400'):
            remote({}, 'ATTACH DATABASE "x" AS other')
        with self.assertRaisesRegex(ValueError, '400'):
            remote({}, 'SELECT 1 AS n', max_rows=10001)
