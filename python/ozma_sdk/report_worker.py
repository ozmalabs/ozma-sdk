# SPDX-License-Identifier: MIT
"""Bounded, mutually authenticated SQL worker transport for trusted OzmaDS peers."""

import argparse
import base64
import hashlib
import json
import sqlite3
import ssl
from contextlib import closing
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import cycle
from pathlib import Path
from threading import Lock

from . import report_sql

MAX_WIRE = 8 * 1024**2
ROUTE = '/ozma/report/1'


def _encode(value):
    def blob(data):
        if not isinstance(data, bytes):
            raise TypeError('expected binary value')
        return {'$binary': base64.b64encode(data).decode('ascii')}

    raw = json.dumps(value, default=blob, allow_nan=False, separators=(',', ':')).encode()
    if len(raw) > MAX_WIRE:
        raise ValueError('worker wire budget exceeded')
    return raw


def _decode(raw):
    def blob(obj):
        if set(obj) == {'$binary'}:
            return base64.b64decode(obj['$binary'], validate=True)
        return obj

    return json.loads(raw, object_hook=blob)


def _table(value):
    columns, rows = value
    return tuple(columns), tuple(tuple(row) for row in rows)


class _Worker(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        peer = hashlib.sha256(self.connection.getpeercert(binary_form=True)).hexdigest()
        if peer not in self.server.clients or self.path != ROUTE:
            self.send_error(403)
            return
        try:
            size = int(self.headers.get('Content-Length', '-1'))
            if not 0 < size <= MAX_WIRE or 'Transfer-Encoding' in self.headers:
                raise ValueError('invalid length')
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError('incomplete request')
            request = _decode(raw)
            if request['engine'] != sqlite3.sqlite_version:
                raise ValueError('incompatible engine')
            if request['max_rows'] > 10000 or request['max_steps'] > 2000000:
                raise ValueError('worker limit exceeded')
            inputs = {name: _table(value) for name, value in request['tables'].items()}
            result = report_sql.execute(
                inputs,
                request['sql'],
                request['params'],
                max_rows=request['max_rows'],
                max_steps=request['max_steps'],
            )
            response = _encode({'request': hashlib.sha256(raw).hexdigest(), 'table': result})
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            self.send_error(400, 'Report rejected')
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(response)))
        self.end_headers()
        self.wfile.write(response)


class Worker(HTTPServer):
    """One task at a time per endpoint; no local store or publication credentials."""

    def __init__(self, address, *, cert, key, ca, clients):
        self.clients = frozenset(clients)
        if not self.clients:
            raise ValueError('client certificate fingerprints required')
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(cert, key)
        self.context.load_verify_locations(cafile=ca)
        self.context.verify_mode = ssl.CERT_REQUIRED
        super().__init__(address, _Worker)

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(10)
        try:
            return self.context.wrap_socket(sock, server_side=True), address
        except OSError:
            sock.close()
            raise


class RemoteSQL:
    """Round-robin dispatcher for Warehouse.run(executor=..., execute=...)."""

    def __init__(self, addresses, *, cert, key, ca, timeout=30):
        addresses = tuple(addresses)
        if not addresses or timeout <= 0:
            raise ValueError('worker endpoints and positive timeout required')
        self.addresses = cycle(addresses)
        self.lock = Lock()
        self.timeout = timeout
        self.context = ssl.create_default_context(cafile=ca)
        self.context.load_cert_chain(cert, key)

    def __call__(self, tables, sql, params=None, *, max_rows=10000, max_steps=2000000):
        raw = _encode(
            {
                'engine': sqlite3.sqlite_version,
                'tables': tables,
                'sql': sql,
                'params': params,
                'max_rows': max_rows,
                'max_steps': max_steps,
            }
        )
        with self.lock:
            host, port = next(self.addresses)
        with closing(HTTPSConnection(host, port, context=self.context, timeout=self.timeout)) as connection:
            connection.request('POST', ROUTE, body=raw, headers={'Content-Type': 'application/json'})
            response = connection.getresponse()
            size = int(response.getheader('Content-Length', '-1'))
            if response.status != 200 or not 0 < size <= MAX_WIRE or response.chunked:
                raise ValueError(f'worker rejected report: HTTP {response.status}')
            data = _decode(response.read())
            if data['request'] != hashlib.sha256(raw).hexdigest():
                raise ValueError('worker response does not match request')
            columns, rows = _table(data['table'])
            if len(rows) > max_rows:
                raise ValueError('worker output too large')
            return columns, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path, help='JSON with cert, key, ca and clients')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=9443)
    args = parser.parse_args()
    config = json.loads(args.config.read_bytes())
    tls = {key: args.config.parent / config[key] for key in ('cert', 'key', 'ca')}
    with Worker((args.host, args.port), clients=config['clients'], **tls) as worker:
        print(f'Worker listening on {worker.server_address}', flush=True)
        worker.serve_forever()


if __name__ == '__main__':
    main()
