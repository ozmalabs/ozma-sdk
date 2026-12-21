# SPDX-License-Identifier: MIT
"""OzmaQueue: durable byte messages, leased delivery and explicit broker pumps."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import json
import secrets
import sqlite3
import time

_UNSET = object()


@dataclass(frozen=True)
class Delivery:
    channel: str
    message_id: str
    body: bytes
    token: str
    attempts: int
    completed: int = 0
    total: int | None = None
    checkpoint: object = None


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
                CREATE INDEX IF NOT EXISTS ozmaqueue_ready ON ozmaqueue(channel,status,ready,seq);
                CREATE TABLE IF NOT EXISTS ozmaqueue_controls(
                    channel TEXT PRIMARY KEY, paused INTEGER NOT NULL DEFAULT 0,
                    manual INTEGER NOT NULL DEFAULT 0);
                """)
            db.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in db.execute("PRAGMA table_info(ozmaqueue)")}
            for column, kind in [
                ("position", "INTEGER"),
                ("paused", "INTEGER NOT NULL DEFAULT 0"),
                ("completed", "INTEGER NOT NULL DEFAULT 0"),
                ("total", "INTEGER"),
                ("checkpoint", "TEXT"),
                ("yield_requested", "INTEGER NOT NULL DEFAULT 0"),
            ]:
                if column not in columns:
                    db.execute(f"ALTER TABLE ozmaqueue ADD COLUMN {column} {kind}")
            db.commit()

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

    def _control(self, db, channel):
        return db.execute(
            "SELECT paused,manual FROM ozmaqueue_controls WHERE channel=?", (channel,)
        ).fetchone() or (0, 0)

    def pause(self, channel, message_id=None):
        """Stop dispatch immediately. Live workers yield on their next checkpoint."""
        self._pause(channel, message_id, 1)

    def resume(self, channel, message_id=None):
        self._pause(channel, message_id, 0)

    def _pause(self, channel, message_id, flag):
        with self._tx() as db:
            if message_id is None:
                db.execute(
                    "INSERT INTO ozmaqueue_controls(channel,paused) VALUES(?,?) ON CONFLICT(channel) DO UPDATE SET paused=excluded.paused",
                    (channel, flag),
                )
            elif (
                db.execute(
                    "UPDATE ozmaqueue SET paused=? WHERE channel=? AND id=? AND status IN ('ready','leased','running')",
                    (flag, channel, message_id),
                ).rowcount
                != 1
            ):
                raise ValueError("item is not active")

    def _eligible(self, status, held, deadline, attempts, now):
        return (
            not held
            and deadline <= now
            and (status == 'ready' or (
                status in ('leased', 'running') and attempts < self.max_attempts
            ))
        )

    def reorder(self, channel, order, *, expected, interrupt=False):
        """Reorder waiting IDs, optionally including active IDs and requesting cooperative preemption."""
        if type(interrupt) is not bool:
            raise ValueError("invalid interrupt policy")
        order = list(order)
        expected = list(expected)
        if len(order) != len(set(order)) or set(order) != set(expected):
            raise ValueError("expected a permutation")
        with self._tx() as db:
            manual = self._control(db, channel)[1]
            sort = "coalesce(position,seq)" if manual else "status='ready',ready,seq"
            scope = (
                "status!='dead' AND status!='done'" if interrupt else "status='ready'"
            )
            rows = db.execute(
                "SELECT id,coalesce(position,seq),status,paused,ready,attempts FROM ozmaqueue WHERE channel=? AND "
                + scope
                + " ORDER BY "
                + sort,
                (channel,),
            ).fetchall()
            if [r[0] for r in rows] != expected:
                raise ValueError("stale queue order")
            requested = []
            if interrupt:
                now = self.clock()
                previous = {
                    mid: (status, held, deadline, attempts)
                    for mid, _, status, held, deadline, attempts in rows
                }
                # Keep running jobs inside the new active window. Skip delayed/held work.
                active = {
                    mid
                    for mid, (status, held, deadline, _) in previous.items()
                    if status in ("leased", "running") and deadline > now and not held
                }
                eligible = [
                    mid
                    for mid in order
                    if mid in active
                    or self._eligible(*previous[mid], now)
                ]
                requested = [mid for mid in eligible[len(active) :] if mid in active]
                db.execute(
                    "UPDATE ozmaqueue SET yield_requested=0 WHERE channel=? AND yield_requested=1",
                    (channel,),
                )
                db.executemany(
                    "UPDATE ozmaqueue SET yield_requested=1 WHERE channel=? AND id=?",
                    [(channel, mid) for mid in requested],
                )
            db.executemany(
                "UPDATE ozmaqueue SET position=? WHERE channel=? AND id=?",
                [
                    (pos, channel, mid)
                    for pos, mid in zip(sorted(r[1] for r in rows), order)
                ],
            )
            db.execute(
                "INSERT INTO ozmaqueue_controls(channel,manual) VALUES(?,1) ON CONFLICT(channel) DO UPDATE SET manual=1",
                (channel,),
            )
            return requested

    def inspect(self, channel, *, limit=100, offset=0):
        """Current work, without payloads, private checkpoints or lease credentials."""
        if not 1 <= limit <= 1000 or offset < 0:
            raise ValueError("invalid page")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("BEGIN")
            paused, manual = self._control(db, channel)
            now = self.clock()
            sort = "coalesce(position,seq)" if manual else "status='ready',ready,seq"
            rows = db.execute(
                "SELECT id,status,paused,completed,total,attempts,ready,yield_requested FROM ozmaqueue WHERE channel=? AND status!='done' ORDER BY "
                + sort
                + " LIMIT ? OFFSET ?",
                (channel, limit, offset),
            )
            items = []
            for (
                mid,
                status,
                held,
                completed,
                total,
                attempts,
                deadline,
                preempt,
            ) in rows:
                active = status in ("leased", "running") and deadline > now
                items.append(
                    dict(
                        message_id=mid,
                        status=status,
                        completed=completed,
                        total=total,
                        attempts=attempts,
                        paused=bool(held),
                        pause_requested=bool(active and (paused or held)),
                        interrupt_requested=bool(active and preempt),
                        expired=status in ("leased", "running") and not active,
                        eligible=not paused and self._eligible(status, held, deadline, attempts, now),
                    )
                )
            return dict(paused=bool(paused), manual=bool(manual), items=items)

    def progress(self, item, completed, *, total=None, checkpoint=_UNSET, seconds=30):
        """Commit durable progress and renew. False means stop now; ownership was released."""
        if (
            not 1 <= seconds <= 86400
            or type(completed) != int
            or not 0 <= completed < 2**63
            or (
                total is not None
                and (type(total) != int or not completed <= total < 2**63)
            )
        ):
            raise ValueError("invalid progress")
        encoded = (
            json.dumps(checkpoint, allow_nan=False, separators=(",", ":"))
            if checkpoint is not _UNSET
            else ""
        )
        if len(encoded) > 65536:
            raise ValueError("checkpoint too large")
        with self._tx() as db:
            now = self.clock()
            args = (item.channel, item.message_id, item.token, now)
            row = db.execute(
                "SELECT paused,completed,total,yield_requested FROM ozmaqueue WHERE channel=? AND id=? AND token=? AND ready>? AND status IN ('leased','running')",
                args,
            ).fetchone()
            if not row:
                raise ValueError("expired or superseded lease")
            held, prior, known, preempt = row
            if completed < prior or (
                known is not None and (completed > known or total not in (None, known))
            ):
                raise ValueError("inconsistent progress")
            stop = bool(held or preempt or self._control(db, item.channel)[0])
            db.execute(
                """UPDATE ozmaqueue SET status=?,completed=?,total=coalesce(total,?),checkpoint=coalesce(?,checkpoint),ready=?,token=?,attempts=attempts-?,yield_requested=0
                WHERE channel=? AND id=?""",
                (
                    "ready" if stop else "running",
                    completed,
                    total,
                    encoded or None,
                    now if stop else now + int(seconds * 1e9),
                    None if stop else item.token,
                    int(stop),
                    item.channel,
                    item.message_id,
                ),
            )
            return not stop

    def claim(self, channel, *, seconds=30):
        if not 1 <= seconds <= 86400:
            raise ValueError("invalid lease")
        with self._tx() as db:
            paused, manual = self._control(db, channel)
            if paused:
                return None
            now = self.clock()
            token = secrets.token_hex(24)
            db.execute(
                "UPDATE ozmaqueue SET status='dead',token=NULL WHERE channel=? AND status IN ('leased','running') AND ready<=? AND attempts>=?",
                (channel, now, self.max_attempts),
            )
            row = db.execute(
                "SELECT id,body,attempts,completed,total,checkpoint FROM ozmaqueue WHERE channel=? AND paused=0 AND status IN ('ready','leased','running') AND ready<=? ORDER BY "
                + ("coalesce(position,seq)" if manual else "ready,seq")
                + " LIMIT 1",
                (channel, now),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE ozmaqueue SET status='leased',ready=?,token=?,attempts=attempts+1,yield_requested=0 WHERE channel=? AND id=?",
                (now + int(seconds * 1e9), token, channel, row[0]),
            )
            return Delivery(
                channel,
                row[0],
                row[1],
                token,
                row[2] + 1,
                row[3],
                row[4],
                json.loads(row[5]) if row[5] else None,
            )

    def settle(self, item, *, success, delay=0):
        if type(success) != bool or not 0 <= delay <= 86400:
            raise ValueError("invalid settlement")
        with self._tx() as db:
            now = self.clock()
            changed = db.execute(
                """UPDATE ozmaqueue SET token=NULL,yield_requested=0,ready=?,body=CASE WHEN ? THEN NULL ELSE body END,
                status=CASE WHEN ? THEN 'done' WHEN attempts>=? THEN 'dead' ELSE 'ready' END
                WHERE channel=? AND id=? AND status IN ('leased','running') AND token=? AND ready>?
                AND (?=0 OR total IS NULL OR total=completed)""",
                (
                    now + int(delay * 1e9),
                    success,
                    success,
                    self.max_attempts,
                    item.channel,
                    item.message_id,
                    item.token,
                    now,
                    success,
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
                raise RuntimeError("publication not confirmed")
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
