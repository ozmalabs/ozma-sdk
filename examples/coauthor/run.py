# SPDX-License-Identifier: MIT
"""Trusted localhost coauthoring demo. Each tab has its own participant session."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from changes import Changes
from ozma_sdk.ozma_delta import Conflict, Document

SEED = 'Project brief\n\nOur team will review the first draft on Monday.\n\nPlease add your suggestions before the meeting.'


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def reply(self, status, value, mime='application/json'):
        body = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_GET(self):
        if self.path in (
            '/discussion.js',
            '/review.js',
            '/typing.js',
            '/offline.js',
            '/vault.js',
            '/worker.js',
        ):
            return self.reply(200, Path(__file__).with_name(self.path[1:]).read_bytes(), 'text/javascript')
        if self.path != '/':
            return self.send_error(404)
        self.reply(200, Path(__file__).with_name('index.html').read_bytes(), 'text/html')

    def do_POST(self):
        host = f'127.0.0.1:{self.server.server_port}'
        if self.headers.get('Host') != host or self.headers.get('Origin') != 'http://' + host:
            return self.send_error(403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 65536:
                raise ValueError('expected up to 64 KiB')
            data = json.loads(self.rfile.read(size))
            result = self.server.changes.call(self.path, data)
        except Conflict as error:
            return self.reply(409, {'error': str(error)})
        except (PermissionError, ValueError) as error:
            return self.reply(400, {'error': str(error)})
        except (KeyError, TypeError, RecursionError):
            return self.reply(400, {'error': 'invalid request'})
        self.reply(200, result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('--port', type=int, default=8787)
    parser.add_argument('--require-tracking', action='store_true')
    args = parser.parse_args()
    with ThreadingHTTPServer(('127.0.0.1', args.port), Handler) as http:
        http.document = Document(args.database, SEED, tracking=args.require_tracking)
        http.changes = Changes(http.document)
        print(f'Open http://127.0.0.1:{http.server_port}/ in two tabs', flush=True)
        http.serve_forever()
