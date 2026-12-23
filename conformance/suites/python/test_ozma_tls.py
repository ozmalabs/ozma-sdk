# SPDX-License-Identifier: MIT
import hashlib
import http.client as http_client
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from ozma_sdk.ozma_s3 import server
from ozma_sdk.ozma_tls import TLSConfig
from ozma_sdk.ozmads_objects import Objects


@unittest.skipUnless(shutil.which('openssl'), 'requires OpenSSL CLI')
class MutualTLS(unittest.TestCase):
    def test_grants_are_certificate_bucket_and_method_scoped(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def openssl(*args):
                subprocess.run(
                    ['openssl', *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )

            openssl(
                'req',
                '-x509',
                '-newkey',
                'rsa:2048',
                '-nodes',
                '-keyout',
                str(root / 'ca.key'),
                '-out',
                str(root / 'ca.pem'),
                '-subj',
                '/CN=test CA',
                '-addext',
                'basicConstraints=critical,CA:TRUE',
                '-addext',
                'keyUsage=critical,keyCertSign,cRLSign',
                '-days',
                '1',
            )
            for name in ('server', 'client', 'unlisted'):
                openssl(
                    'req',
                    '-newkey',
                    'rsa:2048',
                    '-nodes',
                    '-keyout',
                    str(root / f'{name}.key'),
                    '-out',
                    str(root / f'{name}.csr'),
                    '-subj',
                    f'/CN={name}',
                    '-addext',
                    'subjectAltName=IP:127.0.0.1' if name == 'server' else 'subjectAltName=DNS:client',
                )
                openssl(
                    'x509',
                    '-req',
                    '-in',
                    str(root / f'{name}.csr'),
                    '-CA',
                    str(root / 'ca.pem'),
                    '-CAkey',
                    str(root / 'ca.key'),
                    '-CAcreateserial',
                    '-copy_extensions',
                    'copy',
                    '-out',
                    str(root / f'{name}.pem'),
                    '-days',
                    '1',
                )
            der = ssl.PEM_cert_to_DER_cert((root / 'client.pem').read_text())
            fingerprint = hashlib.sha256(der).hexdigest()
            config = TLSConfig(
                root / 'server.pem',
                root / 'server.key',
                root / 'ca.pem',
                {fingerprint: {'sample': ['PUT', 'GET'], 'readonly': ['GET']}},
            )
            objects = Objects(root / 'objects.db')
            with server(objects, tls=config) as http:
                thread = threading.Thread(target=http.serve_forever)
                thread.start()
                self.addCleanup(thread.join)
                self.addCleanup(http.server_close)
                self.addCleanup(http.shutdown)

                def request(method, path, cert='client', body=None):
                    context = ssl.create_default_context(cafile=str(root / 'ca.pem'))
                    context.verify_flags |= ssl.VERIFY_X509_STRICT
                    if cert:
                        context.load_cert_chain(str(root / f'{cert}.pem'), str(root / f'{cert}.key'))
                    conn = http_client.HTTPSConnection('127.0.0.1', http.server_port, context=context)
                    try:
                        conn.request(method, path, body=body)
                        response = conn.getresponse()
                        response.read()
                        return response.status
                    finally:
                        conn.close()

                self.assertEqual(request('PUT', '/sample'), 200)
                self.assertEqual(request('PUT', '/sample/item', body=b'ok'), 200)
                self.assertEqual(request('GET', '/sample/item'), 200)
                self.assertEqual(request('GET', '/sample/item', cert='unlisted'), 403)
                self.assertEqual(request('PUT', '/readonly/item', body=b'no'), 403)
                self.assertEqual(request('GET', '/unlisted/item'), 403)
                with self.assertRaises((ssl.SSLError, OSError, http_client.HTTPException)):
                    request('GET', '/sample/item', cert=False)
