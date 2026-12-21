# SPDX-License-Identifier: MIT
"""Durable UTC fixed-interval schedules backed by an OzmaQueue database."""

import hashlib
import sqlite3
from contextlib import closing


class OzmaQueueSchedule:
    """Persist recurring ticks and atomically enqueue each occurrence."""

    def __init__(self, queue):
        self.queue = queue
        with closing(sqlite3.connect(queue.path)) as db, db:
            db.executescript("""CREATE TABLE IF NOT EXISTS ozma_schedules(
                id TEXT PRIMARY KEY, channel TEXT NOT NULL, body BLOB NOT NULL,
                interval_ns INTEGER NOT NULL, anchor_ns INTEGER NOT NULL,
                grace_ns INTEGER NOT NULL, single_flight INTEGER NOT NULL,
                paused INTEGER NOT NULL DEFAULT 0, cancelled INTEGER NOT NULL DEFAULT 0,
                next_ns INTEGER);
                CREATE TABLE IF NOT EXISTS ozma_schedule_ticks(
                schedule_id TEXT NOT NULL, tick INTEGER NOT NULL,
                PRIMARY KEY(schedule_id,tick));""")
            db.execute("BEGIN IMMEDIATE")
            columns = {r[1] for r in db.execute("PRAGMA table_info(ozma_schedules)")}
            if "next_ns" not in columns:
                db.execute("ALTER TABLE ozma_schedules ADD COLUMN next_ns INTEGER")
            db.execute(
                "UPDATE ozma_schedules SET next_ns=anchor_ns WHERE next_ns IS NULL"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS ozma_schedule_due ON ozma_schedules(cancelled,paused,next_ns,id)"
            )

    @staticmethod
    def occurrence_id(schedule_id, tick):
        return (
            "schedule-"
            + hashlib.sha256(schedule_id.encode("utf8")).hexdigest()
            + "-"
            + str(tick)
        )

    def create(
        self,
        schedule_id,
        channel,
        body,
        interval_ns,
        *,
        start_ns=None,
        grace_ns=None,
        single_flight=True,
    ):
        if (
            not isinstance(schedule_id, str)
            or not schedule_id
            or not isinstance(channel, str)
            or not isinstance(body, bytes)
            or len(body) > self.queue.max_bytes
            or type(interval_ns) is not int
            or interval_ns <= 0
            or (grace_ns is not None and (type(grace_ns) is not int or grace_ns < 0))
            or type(single_flight) is not bool
        ):
            raise ValueError("invalid schedule")
        try:
            encoded_channel = channel.encode("utf8")
        except UnicodeEncodeError:
            raise ValueError("invalid channel") from None
        if not 1 <= len(encoded_channel) <= 255 or b"\0" in encoded_channel:
            raise ValueError("invalid channel")
        start_ns = self.queue.clock() if start_ns is None else start_ns
        if type(start_ns) is not int:
            raise ValueError("invalid start")
        grace = interval_ns - 1 if grace_ns is None else grace_ns
        with self.queue._tx() as db:
            db.execute(
                "INSERT INTO ozma_schedules(id,channel,body,interval_ns,anchor_ns,grace_ns,single_flight,next_ns) VALUES(?,?,?,?,?,?,?,?)",
                (
                    schedule_id,
                    channel,
                    body,
                    interval_ns,
                    start_ns,
                    grace,
                    int(single_flight),
                    start_ns,
                ),
            )
        return schedule_id

    def pause(self, schedule_id):
        self._flag(schedule_id, "paused", 1)

    def resume(self, schedule_id):
        self._flag(schedule_id, "paused", 0)

    def cancel(self, schedule_id):
        self._flag(schedule_id, "cancelled", 1)

    def _flag(self, schedule_id, field, value):
        with self.queue._tx() as db:
            if (
                db.execute(
                    "UPDATE ozma_schedules SET " + field + "=? WHERE id=?",
                    (value, schedule_id),
                ).rowcount
                != 1
            ):
                raise KeyError(schedule_id)

    def tick(self, *, limit=100):
        if type(limit) is not int or not 1 <= limit <= 10000:
            raise ValueError("invalid tick limit")
        count = 0
        with self.queue._tx() as db:
            now = self.queue.clock()
            rows = db.execute(
                "SELECT id,channel,interval_ns,anchor_ns,grace_ns,single_flight,next_ns FROM ozma_schedules WHERE paused=0 AND cancelled=0 AND next_ns<=? ORDER BY next_ns,id LIMIT ?",
                (now, limit),
            ).fetchall()
            for sid, channel, interval, anchor, grace, single, scheduled in rows:
                latest = (now - anchor) // interval
                if latest < 0:
                    continue
                if latest > 2**63 - 1:
                    # A pre-epoch anchor can exhaust the signed tick counter first.
                    db.execute("UPDATE ozma_schedules SET cancelled=1 WHERE id=?", (sid,))
                    continue
                due = anchor + latest * interval
                next_ns = anchor + (latest + 1) * interval
                # Match the native scheduler: finish the last representable tick
                # without binding an overflowing deadline or replaying it on reopen.
                if next_ns > 2**63 - 1:
                    db.execute("UPDATE ozma_schedules SET cancelled=1 WHERE id=?", (sid,))
                else:
                    db.execute(
                        "UPDATE ozma_schedules SET next_ns=? WHERE id=?", (next_ns, sid)
                    )
                if now - due > grace:
                    continue
                occurrence = self.occurrence_id(sid, latest)
                if single:
                    previous = db.execute(
                        "SELECT MAX(tick) FROM ozma_schedule_ticks WHERE schedule_id=?",
                        (sid,),
                    ).fetchone()[0]
                    if previous is not None:
                        previous_id = self.occurrence_id(sid, previous)
                        if db.execute(
                            "SELECT 1 FROM ozmaqueue WHERE channel=? AND id=? AND status IN ('ready','leased','running')",
                            (channel, previous_id),
                        ).fetchone():
                            continue
                if db.execute(
                    "SELECT 1 FROM ozma_schedule_ticks WHERE schedule_id=? AND tick=?",
                    (sid, latest),
                ).fetchone():
                    continue
                body = db.execute(
                    "SELECT body FROM ozma_schedules WHERE id=?", (sid,)
                ).fetchone()[0]
                try:
                    self.queue.enqueue(channel, body, message_id=occurrence, db=db)
                except ValueError:
                    continue
                db.execute("INSERT INTO ozma_schedule_ticks VALUES(?,?)", (sid, latest))
                count += 1
        return count


Schedule = OzmaQueueSchedule
