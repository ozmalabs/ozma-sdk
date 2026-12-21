# SPDX-License-Identifier: MIT
"""Read-only mutual TLS pull service for an explicitly authorized ledger stream."""

import base64
import hashlib
import json
import ssl
from contextlib import closing
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .delta_events import envelope

MAX_BYTES = 4 * 1024**2


def _message(page):
    return (
        b'org.ozma.delta-page/1\0'
        + json.dumps(page, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    )


class Subscription:
    """One stream per fixed scope set. Only replicate causally closed scope sets."""

    def __init__(self, ledger, stream, scopes, *, signer, private_key):
        if not stream or not isinstance(scopes, (tuple, list, set, frozenset)) or not scopes:
            raise ValueError('expected stream and authorized scopes')
        self.ledger, self.stream, self.scopes = ledger, stream, frozenset(scopes)
        self.signer, self.key = signer, private_key

    def page(self, after=None, limit=100):
        if type(limit) is not int or not 1 <= limit <= 250:
            raise ValueError('invalid page limit')
        cursor = None
        found = after is None
        records = []
        visible = set()
        while batch := self.ledger.feed(after=cursor, limit=250):
            for row in batch:
                cursor = row['point']
                if row['scope'] not in self.scopes:
                    continue
                if not visible.issuperset(row['parents']):
                    raise PermissionError('stream is not causally closed')
                visible.add(cursor)
                if found:
                    records.append(envelope(row, signer=self.signer, private_key=self.key))
                    if len(records) == limit:
                        break
                elif cursor == after:
                    found = True
            if len(records) == limit:
                break
        if not found:
            raise ValueError('invalid cursor')
        page = {'stream': self.stream, 'signer': self.signer, 'after': after, 'events': records}
        return {**page, 'signature': base64.b64encode(self.key.sign(_message(page))).decode()}


class _Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass

    def do_POST(self):
        peer = hashlib.sha256(self.connection.getpeercert(binary_form=True)).hexdigest()
        if peer not in self.server.clients or self.path != '/events':
            return self.send_error(403)
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 1024 or 'Transfer-Encoding' in self.headers:
                raise ValueError('invalid request')
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError('truncated request')
            query = json.loads(raw)
            data = json.dumps(
                self.server.subscription.page(after=query['after'], limit=query['limit'])
            ).encode()
        except (ValueError, TypeError, KeyError, PermissionError, RecursionError):
            return self.send_error(400)
        if len(data) > MAX_BYTES:
            return self.send_error(413)
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)


def serve(address, subscription, *, context, clients):
    if context.protocol != ssl.PROTOCOL_TLS_SERVER or context.verify_mode != ssl.CERT_REQUIRED or not clients:
        raise ValueError('mutual TLS and explicit certificate grants required')
    http = ThreadingHTTPServer(address, _Handler)
    http.clients = frozenset(clients)
    http.subscription = subscription
    http.socket = context.wrap_socket(http.socket, server_side=True, do_handshake_on_connect=False)
    return http


def pull(replica, address, *, context, stream, signer, public_key, limit=100):
    if replica.stream != stream:
        raise ValueError('replica stream mismatch')
    if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError('verified TLS required')
    after = replica.cursor()
    with closing(HTTPSConnection(*address, context=context, timeout=10)) as client:
        client.request('POST', '/events', body=json.dumps({'after': after, 'limit': limit}).encode())
        response = client.getresponse()
        if response.status != 200:
            raise PermissionError(f'event subscription HTTP {response.status}')
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('oversized page')
    page = json.loads(data)
    signature = base64.b64decode(page.pop('signature'), validate=True)
    public_key.verify(signature, _message(page))
    if (
        page['stream'] != stream
        or page['signer'] != signer
        or page['after'] != after
        or len(page['events']) > limit
        or any(event['signer'] != signer for event in page['events'])
    ):
        raise ValueError('unexpected signed page')
    if page['events']:
        replica.ingest(page['events'], after=after)
    return len(page['events'])
