# SPDX-License-Identifier: MIT
"""Mutual TLS configuration and exact-certificate S3 grants."""

import hashlib
import json
import ssl
from pathlib import Path


class TLSConfig:
    """Server TLS files and certificate-fingerprint bucket/method grants."""

    def __init__(self, certfile, keyfile, cafile, grants):
        self.certfile = str(certfile)
        self.keyfile = str(keyfile)
        self.cafile = str(cafile)
        self.grants = {}
        for fingerprint, buckets in grants.items():
            fingerprint = fingerprint.replace(':', '').lower()
            if len(fingerprint) != 64 or any(c not in '0123456789abcdef' for c in fingerprint):
                raise ValueError('client fingerprint must be SHA256 hex')
            if not isinstance(buckets, dict) or fingerprint in self.grants:
                raise ValueError('grants must map buckets to HTTP methods')
            for methods in buckets.values():
                if not isinstance(methods, list) or not set(methods) <= {'GET', 'PUT', 'HEAD', 'DELETE'}:
                    raise ValueError('expected a list of S3 methods')
            self.grants[fingerprint] = {bucket: frozenset(methods) for bucket, methods in buckets.items()}

    @classmethod
    def from_json(cls, filename):
        path = Path(filename)
        config = json.loads(path.read_text())
        return cls(
            path.parent / config['cert'],
            path.parent / config['key'],
            path.parent / config['ca'],
            config['grants'],
        )

    def context(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_cert_chain(self.certfile, self.keyfile)
        context.load_verify_locations(cafile=self.cafile)
        return context

    def allows(self, peer_cert, bucket, method):
        fingerprint = hashlib.sha256(peer_cert).hexdigest()
        return method in self.grants.get(fingerprint, {}).get(bucket, ())
