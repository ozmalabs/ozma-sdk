# SPDX-License-Identifier: MIT
"""Loopback structured editor. Run `python grid.py DIR` or provision a displayed key with --enroll."""

import argparse
import base64
import hashlib
import json
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ozma_sdk.coauthor import Conflict
from ozma_sdk.delta_devices import Devices
from ozma_sdk.delta_structure import create, targets
from ozma_sdk.delta_structured import Structured

RESOURCE = 'example:sheet'


def provision(root, principal, device, key):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    registry = Devices(root / 'identities.db')
    with closing(registry.db):
        registry.enroll(
            principal, device, Ed25519PublicKey.from_public_bytes(base64.b64decode(key, validate=True))
        )
        registry.grant(principal, RESOURCE, ['read', 'edit', 'review'])


def request(root, path, data):
    registry = Devices(root / 'identities.db')
    with closing(registry.db):
        device = data['device']
        payload = data['payload']
        body = json.loads(payload)
        if body['action'] not in ('read', 'edit', 'review'):
            raise ValueError('unknown operation')
        action = RESOURCE + ':' + body['action'] + ':' + hashlib.sha256(payload.encode()).hexdigest()
        if path == '/challenge':
            return {'message': base64.b64encode(registry.challenge(device, action)).decode()}
        actor = registry.authenticate(device, action, base64.b64decode(data['signature'], validate=True))
        if not actor or not registry.authorize(RESOURCE, actor, body['action']):
            raise PermissionError('invalid device')
        if body.get('project'):
            from project_editor import project_request

            return project_request(root, registry, actor, body)
        initial = create(RESOURCE, ['Forecast'], [[['Team', 'Budget'], ['Research', '100']]])
        doc = Structured(
            root / 'sheet.db',
            initial,
            authorize=registry.authorize,
            validate=lambda s: all(len(v) <= 2048 for v in targets(s).values()),
        )
        if body['action'] == 'edit':
            return {'id': doc.propose(actor, body['revision'], body['edits'])}
        if body['action'] == 'review':
            return doc.review(actor, body['id'], body['accept'])
        if body['action'] == 'read':
            return doc.review_view(actor)
        raise ValueError('unknown operation')


class GridHandler(BaseHTTPRequestHandler):
    timeout = 10

    def reply(self, code, content, mime='application/json'):
        self.send_response(code)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Frame-Options', 'DENY')
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path == '/device_store.js':
            return self.reply(
                200, Path(__file__).with_name('device_store.js').read_bytes(), 'text/javascript'
            )
        if self.path != '/':
            return self.send_error(404)
        self.reply(200, Path(__file__).with_name('grid.html').read_bytes(), 'text/html')

    def do_POST(self):
        host = f'127.0.0.1:{self.server.server_port}'
        if (
            self.headers.get('Host') != host
            or self.headers.get('Origin') != 'http://' + host
            or self.path not in ('/challenge', '/call')
        ):
            return self.send_error(403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 65536:
                raise ValueError('invalid size')
            result = request(self.server.root, self.path, json.loads(self.rfile.read(size)))
        except (KeyError, ValueError, Conflict, PermissionError, TypeError, RecursionError, AttributeError):
            return self.reply(
                400, b'{"error":"Check enrollment, access and revision. Refresh before retrying."}'
            )
        self.reply(200, json.dumps(result).encode())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--enroll', nargs=3, metavar=('PRINCIPAL', 'DEVICE', 'PUBLIC_KEY'))
    args = parser.parse_args()
    args.root.mkdir(exist_ok=True, parents=True)
    if args.enroll:
        provision(args.root, *args.enroll)
    else:
        with ThreadingHTTPServer(('127.0.0.1', 8791), GridHandler) as server:
            server.root = args.root
            server.serve_forever()
