# SPDX-License-Identifier: MIT
"""Loopback S3 subset with optional mutual TLS for trusted OzmaDS deployments."""

import argparse
import base64
import binascii
import hashlib
import re
import sqlite3
from datetime import UTC, datetime
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, quote, unquote
from xml.etree import ElementTree as ET

from .ozmads_objects import EVENTUAL, MAX_BODY, STRONG, ObjectError, Objects


def _xml(name, values):
    node = ET.Element(name)
    for k, value in values.items():
        ET.SubElement(node, k).text = str(value)
    return node


class _Handler(BaseHTTPRequestHandler):
    timeout = 15
    def log_message(self, *args):
        pass

    def _answer(self, status, body=b'', headers=None):
        self.send_response(status)
        self.send_header('Content-Length', str(len(body)))
        for key, value in (headers or {}).items():
            if value is not None:
                self.send_header(key, str(value))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def _error(self, error):
        body = ET.tostring(_xml('Error', {'Code': error.code, 'Message': error.code}))
        self._answer(error.status, body, {'Content-Type': 'application/xml'})

    def _request(self):
        tls = getattr(self.server, 'tls', None)
        if tls is not None:
            peer = self.connection.getpeercert(binary_form=True)
            bucket = self.path.partition('?')[0][1:].partition('/')[0]
            if not peer or not tls.allows(peer, bucket, self.command):
                return self._error(ObjectError('AccessDenied', 403))
        try:
            self._dispatch()
        except ObjectError as error:
            self._error(error)
        except (UnicodeError, ValueError):
            self._error(ObjectError('InvalidArgument'))
        except sqlite3.Error:
            self._error(ObjectError('ServiceUnavailable', 503))

    do_PUT = do_GET = do_HEAD = do_DELETE = _request

    def _dispatch(self):
        path, _, query = self.path.partition('?')
        bucket, _, key = path[1:].partition('/')
        key = unquote(key, errors='strict')
        pairs = parse_qsl(query, keep_blank_values=True, errors='strict')
        # Recent rclone/AWS clients annotate GetObject with its operation name.
        if key and self.command == 'GET' and pairs == [('x-id', 'GetObject')]:
            pairs = []
        params = dict(pairs)
        allowed = {
            'list-type',
            'prefix',
            'max-keys',
            'continuation-token',
            'start-after',
            'encoding-type',
            'delimiter',
        }
        if (
            len(params) != len(pairs)
            or (params and (key or self.command != 'GET'))
            or set(params) - allowed
            or 'Authorization' in self.headers
            or 'Transfer-Encoding' in self.headers
            or 'If-Modified-Since' in self.headers
            or 'If-Unmodified-Since' in self.headers
            or any(
                k.lower().startswith(
                    (
                        'x-amz-copy-',
                        'x-amz-server-side-',
                        'x-amz-meta-',
                        'x-amz-acl',
                        'x-amz-storage-class',
                        'x-amz-tagging',
                        'x-amz-object-lock',
                    )
                )
                for k in self.headers
            )
        ):
            raise ObjectError('NotImplemented', 501)
        db = self.server.objects
        if not key:
            if self.command == 'PUT':
                if int(self.headers.get('Content-Length', '0')):
                    raise ObjectError('NotImplemented', 501)
                db.create(bucket, mode=self.server.mode, lag_ms=self.server.lag_ms)
                return self._answer(200, headers={'Location': '/' + bucket})
            mode, lag = db.policy(bucket)
            if self.command == 'HEAD':
                return self._answer(
                    200,
                    headers={
                        'x-ozma-consistency': mode,
                        'x-ozma-validation': db.validation_rule(bucket),
                        'x-ozma-lag-ms': lag,
                        'x-ozma-fidelity': 'exact-object-body',
                        'x-ozma-availability': 'local-authority',
                        'x-ozma-lifecycle': 'current-visible-revision',
                    },
                )
            if self.command == 'GET' and params.get('list-type') == '2':
                return self._listing(bucket, params)
            raise ObjectError('NotImplemented', 501)
        conditions = {
            'if_match': self.headers.get('If-Match'),
            'if_none_match': self.headers.get('If-None-Match'),
        }
        if self.command in ('GET', 'HEAD'):
            if any(v is not None for v in conditions.values()):
                raise ObjectError('NotImplemented', 501)
            item = db.get(bucket, key)
            headers = {
                'ETag': item['etag'],
                'Content-Type': item['content_type'],
                'Accept-Ranges': 'bytes',
                'Last-Modified': formatdate(item['written'] / 1e9, usegmt=True),
                'x-ozma-revision': item['seq'],
            }
            body = item['body']
            if 'Range' in self.headers:
                match = re.fullmatch(r'bytes=(\d*)-(\d*)', self.headers['Range'])
                if not match or not any(match.groups()):
                    raise ObjectError('InvalidRange', 416)
                start, end = match.groups()
                first = int(start) if start else max(0, len(body) - int(end))
                last = min(len(body) - 1, int(end)) if start and end else len(body) - 1
                if first > last:
                    raise ObjectError('InvalidRange', 416)
                headers['Content-Range'] = f'bytes {first}-{last}/{len(body)}'
                return self._answer(206, body[first : last + 1], headers)
            return self._answer(200, body, headers)
        if self.command == 'DELETE':
            result = db.delete(bucket, key, **conditions)
        else:
            length = int(self.headers.get('Content-Length', '-1'))
            if not 0 <= length <= MAX_BODY:
                raise ObjectError('InvalidRequest')
            data = self.rfile.read(length)
            if len(data) != length:
                raise ObjectError('IncompleteBody')
            checks = {
                'x-amz-checksum-crc32': binascii.crc32(data).to_bytes(4, 'big'),
                'x-amz-checksum-sha256': hashlib.sha256(data).digest(),
                'content-md5': hashlib.md5(data, usedforsecurity=False).digest(),
            }
            for header in self.headers:
                name = header.lower()
                if name.startswith('x-amz-checksum-') and name not in checks:
                    raise ObjectError('NotImplemented', 501)
                if name in checks and self.headers[header] != base64.b64encode(checks[name]).decode():
                    raise ObjectError('BadDigest')
            result = db.put(
                bucket, key, data, self.headers.get('Content-Type', 'application/octet-stream'), **conditions
            )
        self._answer(
            204 if self.command == 'DELETE' else 200,
            headers={
                'ETag': result['etag'],
                'x-ozma-revision': result['revision'],
                'x-ozma-consistency': result['mode'],
            },
        )

    def _listing(self, bucket, params):
        prefix = params.get('prefix', '')
        limit = int(params.get('max-keys', '1000'))
        after = params.get('start-after', '')
        if 'continuation-token' in params:
            after = base64.b64decode(params['continuation-token'], altchars=b'-_', validate=True).decode()
        delimiter = params.get('delimiter', '')
        rows, more = self.server.objects.list(
            bucket, prefix=prefix, after=after, limit=limit, delimiter=delimiter
        )
        encode = params.get('encoding-type') == 'url'
        root = _xml(
            'ListBucketResult',
            {
                'Name': bucket,
                'Prefix': quote(prefix) if encode else prefix,
                'MaxKeys': limit,
                'KeyCount': len(rows),
                'IsTruncated': str(more).lower(),
            },
        )
        root.set('xmlns', 'http://s3.amazonaws.com/doc/2006-03-01/')
        if delimiter:
            ET.SubElement(root, 'Delimiter').text = delimiter
        if encode:
            ET.SubElement(root, 'EncodingType').text = 'url'
        if more:
            ET.SubElement(root, 'NextContinuationToken').text = base64.urlsafe_b64encode(
                rows[-1]['key'].encode()
            ).decode()
        for row in rows:
            if row.get('group'):
                root.append(_xml('CommonPrefixes', {'Prefix': quote(row['key']) if encode else row['key']}))
                continue
            stamp = datetime.fromtimestamp(row['written'] / 1e9, UTC)
            root.append(
                _xml(
                    'Contents',
                    {
                        'Key': quote(row['key']) if encode else row['key'],
                        'LastModified': stamp.strftime('%Y-%m-%dT%H:%M:%S.000Z'),
                        'ETag': row['etag'],
                        'Size': row['size'],
                        'StorageClass': 'STANDARD',
                    },
                )
            )
        self._answer(200, ET.tostring(root, encoding='utf-8'), {'Content-Type': 'application/xml'})


def server(objects, *, port=0, mode=STRONG, lag_ms=0, tls=None):
    """The policy applies to newly created buckets. Existing buckets retain theirs."""
    context = tls.context() if tls is not None else None
    http = ThreadingHTTPServer(('127.0.0.1', port), _Handler)
    http.objects, http.mode, http.lag_ms, http.tls = objects, mode, lag_ms, tls
    if context is not None:
        http.socket = context.wrap_socket(http.socket, server_side=True, do_handshake_on_connect=False)
    return http


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database')
    parser.add_argument('--port', type=int, default=9080)
    parser.add_argument('--eventual-ms', type=int, default=0)
    parser.add_argument('--tls-config', help='JSON file containing TLS files and client grants')
    args = parser.parse_args()
    if not 0 <= args.eventual_ms <= 86400000:
        parser.error('expected 0 to 86400000 milliseconds')
    from .ozma_tls import TLSConfig

    tls = TLSConfig.from_json(args.tls_config) if args.tls_config else None
    with server(
        Objects(args.database),
        port=args.port,
        mode=EVENTUAL if args.eventual_ms else STRONG,
        lag_ms=args.eventual_ms,
        tls=tls,
    ) as http:
        scheme = 'https' if tls else 'http'
        print(f'S3 server: {scheme}://127.0.0.1:{http.server_port}', flush=True)
        http.serve_forever()


if __name__ == '__main__':
    main()
