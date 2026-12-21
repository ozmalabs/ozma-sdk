# SPDX-License-Identifier: MIT
import importlib.util
import shutil
import subprocess
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path

from ozma_sdk.ozma_s3 import server
from ozma_sdk.ozmads_objects import EVENTUAL, STRONG, ObjectError, Objects


class Visibility(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'objects.db'
        self.now = 1700000000000000000
        self.store = Objects(self.path, clock=lambda: self.now)

    def test_atomic_create(self):
        self.store.create('demo')

        def write(i):
            try:
                self.store.put('demo', 'same', str(i).encode(), if_none_match='*')
                return 200
            except ObjectError as error:
                return error.status

        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sorted(pool.map(write, range(4))), [200, 412, 412, 412])
        reopened = Objects(self.path)
        pin = reopened.pinned('demo', 'same')
        self.store.delete('demo', 'same')
        self.assertEqual(reopened.list('demo'), ([], False))
        self.assertEqual(len(pin.read(0, 1)), 1)

    def test_delayed_read_and_authoritative_condition(self):
        self.store.create('demo', mode=EVENTUAL, lag_ms=100)
        first = self.store.put('demo', 'item', b'first')
        self.assertEqual(self.store.list('demo'), ([], False))
        with self.assertRaises(ObjectError):
            self.store.put('demo', 'item', b'other', if_none_match='*')
        self.now += 100_000_000
        self.store.put('demo', 'item', b'second', if_match=first['etag'])
        self.assertEqual(self.store.get('demo', 'item')['body'], b'first')
        with self.assertRaises(ObjectError):
            self.store.delete('demo', 'item', if_match=first['etag'])
        self.now += 100_000_000
        self.assertEqual(self.store.get('demo', 'item')['body'], b'second')

    def test_http_fail_closed(self):
        self.store.create('sample')
        self.store.put('sample', 'a', b'keep')
        with server(self.store) as http:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                for method, path, headers, expected in [
                    ('PUT', '/sample/a', {'x-amz-copy-source': 'sample/b'}, 501),
                    ('PUT', '/sample/a', {'Content-MD5': 'wrong'}, 400),
                    ('GET', '/sample/a', {'Range': 'bytes=10-'}, 416),
                    ('GET', '/sample/a?x-id=GetObject', {}, 200),
                    ('GET', '/sample/a?x-id=GetObject&versionId=old', {}, 501),
                    ('DELETE', '/sample/a?x-id=GetObject', {}, 501),
                    ('DELETE', '/sample/a?versionId=old', {}, 501),
                ]:
                    conn = HTTPConnection('127.0.0.1', http.server_port, timeout=5)
                    conn.request(method, path, body=b'', headers=headers)
                    self.assertEqual(conn.getresponse().status, expected)
                    conn.close()
                self.assertEqual(self.store.get('sample', 'a')['body'], b'keep')
            finally:
                http.shutdown()
                thread.join()

    @unittest.skipUnless(shutil.which('rclone'), 'optional rclone client')
    def test_rclone(self):
        self.store.create('sample')
        self.store.put('sample', 'docs/item.txt', b'from OzmaDS')
        with server(self.store) as http:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                args = [
                    shutil.which('rclone'),
                    '--config',
                    '/dev/null',
                    '--s3-provider',
                    'Other',
                    '--s3-endpoint',
                    f'http://127.0.0.1:{http.server_port}',
                    '--s3-list-version',
                    '2',
                    '--retries',
                    '1',
                    '--low-level-retries',
                    '1',
                ]

                def run(*command):
                    return subprocess.check_output(
                        [*args, *command], env={'HOME': str(self.path.parent)}, timeout=10
                    )

                self.assertEqual(run('lsf', ':s3:sample'), b'docs/\n')
                self.assertEqual(run('cat', ':s3:sample/docs/item.txt'), b'from OzmaDS')
            finally:
                http.shutdown()
                thread.join()

    @unittest.skipUnless(importlib.util.find_spec('boto3'), 'optional boto3 client')
    def test_boto_clients(self):
        import boto3
        from botocore import UNSIGNED
        from botocore.config import Config
        from botocore.exceptions import ClientError

        for mode, lag in [(STRONG, 0), (EVENTUAL, 50)]:
            with self.subTest(mode=mode), server(self.store, mode=mode, lag_ms=lag) as http:
                thread = threading.Thread(target=http.serve_forever, daemon=True)
                thread.start()

                def client():
                    return boto3.client(
                        's3',
                        region_name='us-east-1',
                        endpoint_url=f'http://127.0.0.1:{http.server_port}',
                        config=Config(
                            signature_version=UNSIGNED,
                            s3={'addressing_style': 'path'},
                            retries={'max_attempts': 0},
                        ),
                    )

                try:
                    a, b = client(), client()
                    a.create_bucket(Bucket=mode)
                    self.assertEqual(
                        b.head_bucket(Bucket=mode)['ResponseMetadata']['HTTPHeaders']['x-ozma-consistency'],
                        mode,
                    )
                    args = {'Bucket': mode, 'Key': 'folder/a +é&'}
                    tag = a.put_object(**args, Body=b'first', IfNoneMatch='*')['ETag']
                    with self.assertRaises(ClientError) as error:
                        a.put_object(**args, Body=b'collision', IfNoneMatch='*')
                    self.assertEqual(error.exception.response['Error']['Code'], 'PreconditionFailed')
                    if lag:
                        with self.assertRaises(ClientError):
                            b.get_object(**args)
                        self.assertEqual(b.list_objects_v2(Bucket=mode)['KeyCount'], 0)
                    self.now += lag * 1000000
                    self.assertEqual(b.get_object(**args)['Body'].read(), b'first')
                    self.assertEqual(b.get_object(**args, Range='bytes=1-3')['Body'].read(), b'irs')
                    a.put_object(**args, Body=b'\0second', IfMatch=tag)
                    a.put_object(Bucket=mode, Key='folder/b', Body=b'')
                    self.assertEqual(b.head_object(**args)['ContentLength'], 5 if lag else 7)
                    self.now += lag * 1000000
                    self.assertEqual(b.get_object(**args)['Body'].read(), b'\0second')
                    pages = b.get_paginator('list_objects_v2').paginate(
                        Bucket=mode, Prefix='folder/', PaginationConfig={'PageSize': 1}
                    )
                    self.assertEqual(
                        [r['Key'] for page in pages for r in page['Contents']], [args['Key'], 'folder/b']
                    )
                    a.delete_object(**args)
                    self.assertEqual(b.list_objects_v2(Bucket=mode)['KeyCount'], 2 if lag else 1)
                    self.now += lag * 1000000
                    with self.assertRaises(ClientError) as missing:
                        b.head_object(**args)
                    self.assertEqual(missing.exception.response['ResponseMetadata']['HTTPStatusCode'], 404)
                    self.assertEqual(b.list_objects_v2(Bucket=mode)['KeyCount'], 1)
                finally:
                    http.shutdown()
                    thread.join()
