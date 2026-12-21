# SPDX-License-Identifier: MIT
"""OzmaQueue: durable byte messages, leased delivery and explicit broker pumps."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import secrets
import sqlite3
import time


@dataclass(frozen=True)
class Delivery:
    channel: str
    message_id: str
    body: bytes
    token: str
    attempts: int


class OzmaQueue:
    def __init__(
        self, path, *, clock=time.time_ns, max_attempts=5, max_bytes=1024 * 1024
    ):
        if not 1 <= max_attempts <= 1000 or not 1 <= max_bytes <= 16777216:
            raise ValueError("invalid limits")
        self.path = path
        self.clock = clock
        self.max_attempts = max_attempts
        self.max_bytes = max_bytes
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""CREATE TABLE IF NOT EXISTS ozmaqueue(
                seq INTEGER PRIMARY KEY, channel TEXT NOT NULL, id TEXT NOT NULL,
                body BLOB, digest BLOB NOT NULL, status TEXT NOT NULL, ready INTEGER NOT NULL,
                token TEXT, attempts INTEGER NOT NULL, UNIQUE(channel,id));
                CREATE INDEX IF NOT EXISTS ozmaqueue_ready ON ozmaqueue(channel,status,ready,seq);""")

    @contextmanager
    def _tx(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def enqueue(self, channel, body, *, message_id=None, db=None):
        """Pass a live transaction on this database for atomic outbox writes."""
        if message_id is None:
            message_id = secrets.token_hex(16)
        if (
            not all(
                isinstance(s, str) and 0 < len(s.encode()) <= 255 and "\0" not in s
                for s in (channel, message_id)
            )
            or not isinstance(body, bytes)
            or len(body) > self.max_bytes
        ):
            raise ValueError("invalid message")
        if db is None:
            with self._tx() as tx:
                return self.enqueue(channel, body, message_id=message_id, db=tx)
        if not db.in_transaction:
            raise ValueError("expected active transaction")
        digest = hashlib.sha256(body).digest()
        db.execute(
            "INSERT INTO ozmaqueue(channel,id,body,digest,status,ready,attempts) VALUES(?,?,?,?,'ready',?,0) ON CONFLICT(channel,id) DO NOTHING",
            (channel, message_id, body, digest, self.clock()),
        )
        if db.execute(
            "SELECT digest FROM ozmaqueue WHERE channel=? AND id=?",
            (channel, message_id),
        ).fetchone() != (digest,):
            raise ValueError("message identity mismatch")
        return message_id

    def claim(self, channel, *, seconds=30):
        if not 1 <= seconds <= 86400:
            raise ValueError("invalid lease")
        with self._tx() as db:
            now = self.clock()
            token = secrets.token_hex(24)
            db.execute(
                "UPDATE ozmaqueue SET status='dead',token=NULL WHERE channel=? AND status='leased' AND ready<=? AND attempts>=?",
                (channel, now, self.max_attempts),
            )
            row = db.execute(
                "SELECT id,body,attempts FROM ozmaqueue WHERE channel=? AND status IN ('ready','leased') AND ready<=? ORDER BY ready,seq LIMIT 1",
                (channel, now),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE ozmaqueue SET status='leased',ready=?,token=?,attempts=attempts+1 WHERE channel=? AND id=?",
                (now + int(seconds * 1e9), token, channel, row[0]),
            )
            return Delivery(channel, row[0], row[1], token, row[2] + 1)

    def settle(self, item, *, success, delay=0):
        if type(success) != bool or not 0 <= delay <= 86400:
            raise ValueError("invalid settlement")
        with self._tx() as db:
            now = self.clock()
            changed = db.execute(
                """UPDATE ozmaqueue SET token=NULL,ready=?,body=CASE WHEN ? THEN NULL ELSE body END,
                status=CASE WHEN ? THEN 'done' WHEN attempts>=? THEN 'dead' ELSE 'ready' END
                WHERE channel=? AND id=? AND status='leased' AND token=? AND ready>?""",
                (
                    now + int(delay * 1e9),
                    success,
                    success,
                    self.max_attempts,
                    item.channel,
                    item.message_id,
                    item.token,
                    now,
                ),
            )
            if changed.rowcount != 1:
                raise ValueError("expired or superseded lease")

    def redrive(self, channel, message_id):
        with self._tx() as db:
            if (
                db.execute(
                    "UPDATE ozmaqueue SET status='ready',ready=?,attempts=0 WHERE channel=? AND id=? AND status='dead'",
                    (self.clock(), channel, message_id),
                ).rowcount
                != 1
            ):
                raise ValueError("not dead")

    def counts(self, channel):
        with closing(sqlite3.connect(self.path)) as db:
            return dict(
                db.execute(
                    "SELECT status,count(*) FROM ozmaqueue WHERE channel=? GROUP BY status",
                    (channel,),
                )
            )

    def admit_action(self, channel, *, actor, capability, validate):
        """Transfer a validated request to the fenced work ledger, without executing it."""
        from .delta_queue import WorkQueue
        import json

        item = self.claim(channel)
        if item is None:
            return None
        try:
            # The route is operator-selected. Message data never selects a handler.
            attempt = hashlib.sha256(
                json.dumps([channel, item.message_id], separators=(",", ":")).encode()
            ).hexdigest()
            payload = validate(item.body)
            WorkQueue(self.path, clock=self.clock).enqueue(
                attempt,
                actor,
                capability,
                {"message_id": item.message_id, "channel": channel, "input": payload},
            )
        except Exception:
            self.settle(item, success=False, delay=30)
            raise
        self.settle(item, success=True)
        return attempt

    def forward(self, channel, broker, *, seconds=60):
        """One outbound attempt. Crash after publish can cause redelivery."""
        item = self.claim(channel, seconds=seconds)
        if not item:
            return None
        try:
            if broker.publish(item.body, item.message_id) is False:
                raise RuntimeError('publication not confirmed')
        except Exception:
            self.settle(item, success=False, delay=min(300, 2 ** min(item.attempts, 8)))
            raise
        self.settle(item, success=True)
        return item.message_id

    def ingest(self, channel, broker):
        received = broker.receive()
        if received is None:
            return None
        body, identity, ack, retry = received
        try:
            if not identity:
                raise ValueError("missing source identity")
            self.enqueue(channel, body, message_id=identity)
        except Exception:
            retry()
            raise
        ack()
        return identity
