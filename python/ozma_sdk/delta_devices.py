# SPDX-License-Identifier: MIT
"""Host-managed device identity, challenge authentication, and grants."""

import hashlib
import json
import secrets
import sqlite3
import time


class Devices:
    """Persistent SQLite device registry. Identities are provisioned by the host."""

    CHALLENGE_TTL = 60

    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=30)
        self.db.execute('PRAGMA foreign_keys = ON')
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS devices (
                device TEXT PRIMARY KEY, principal TEXT NOT NULL,
                public_key BLOB NOT NULL, revoked INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS challenges (
                token TEXT PRIMARY KEY, device TEXT NOT NULL REFERENCES devices(device),
                action TEXT NOT NULL, message BLOB NOT NULL, expires REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS grants (
                principal TEXT NOT NULL, resource TEXT NOT NULL, action TEXT NOT NULL,
                PRIMARY KEY (principal, resource, action)
            );
        """)
        self.db.commit()

    @staticmethod
    def _crypto():
        try:
            from cryptography.exceptions import InvalidSignature
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PublicKey,
            )
        except ImportError as exc:
            raise RuntimeError('cryptography is required for Ed25519 authentication') from exc
        return InvalidSignature, serialization, Ed25519PublicKey

    def enroll(self, principal, device, public_key):
        _, serialization, key_type = self._crypto()
        if not isinstance(public_key, key_type) or not all(
            type(s) is str and s.strip() for s in (principal, device)
        ):
            raise ValueError('expected principal, device and Ed25519 public key')
        raw = public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        with self.db:
            self.db.execute(
                'INSERT INTO devices(device, principal, public_key) VALUES (?, ?, ?)',
                (device, principal, raw),
            )

    def revoke(self, device):
        with self.db:
            self.db.execute('UPDATE devices SET revoked=1 WHERE device=?', (device,))
            self.db.execute('DELETE FROM challenges WHERE device=?', (device,))

    def challenge(self, device, action):
        if not all(type(s) is str and s.strip() for s in (device, action)):
            raise ValueError('invalid device or operation')
        nonce = secrets.token_urlsafe(32)
        message = json.dumps(
            ['ozma-device-challenge-v1', device, action, nonce],
            ensure_ascii=False,
            separators=(',', ':'),
        ).encode('utf-8')
        digest = hashlib.sha256(message).hexdigest()
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row = self.db.execute('SELECT revoked FROM devices WHERE device=?', (device,)).fetchone()
            if row is None or row[0]:
                raise ValueError('unknown or revoked device')
            self.db.execute('DELETE FROM challenges WHERE expires<=?', (time.time(),))
            self.db.execute(
                'INSERT INTO challenges(token, device, action, message, expires) VALUES (?, ?, ?, ?, ?)',
                (digest, device, action, message, time.time() + self.CHALLENGE_TTL),
            )
        return message

    def authenticate(self, device, action, signature):
        InvalidSignature, _, Ed25519PublicKey = self._crypto()
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row = self.db.execute(
                'SELECT principal, public_key FROM devices WHERE device=? AND revoked=0',
                (device,),
            ).fetchone()
            if row is None:
                return None
            principal, raw_key = row
            challenges = self.db.execute(
                'SELECT token, message FROM challenges WHERE device=? AND action=? AND expires>?',
                (device, action, time.time()),
            ).fetchall()
            key = Ed25519PublicKey.from_public_bytes(raw_key)
            for token, message in challenges:
                try:
                    key.verify(signature, message)
                except InvalidSignature:
                    continue
                if (
                    self.db.execute(
                        'DELETE FROM challenges WHERE token=? AND expires>?', (token, time.time())
                    ).rowcount
                    == 1
                ):
                    return principal
            return None

    def grant(self, principal, resource, actions):
        if not isinstance(actions, (list, tuple, set, frozenset)) or not all(
            type(s) is str and s.strip() for s in (principal, resource, *actions)
        ):
            raise ValueError('invalid grants')
        with self.db:
            self.db.execute('DELETE FROM grants WHERE principal=? AND resource=?', (principal, resource))
            self.db.executemany(
                'INSERT INTO grants(principal, resource, action) VALUES (?, ?, ?)',
                ((principal, resource, action) for action in set(actions)),
            )

    def authorize(self, resource, principal, action):
        return (
            self.db.execute(
                'SELECT 1 FROM grants WHERE resource=? AND principal=? AND action=?',
                (resource, principal, action),
            ).fetchone()
            is not None
        )
