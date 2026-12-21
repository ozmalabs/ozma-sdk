# SPDX-License-Identifier: MIT
"""Durable, generation-fenced queue actions."""

from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import secrets
import sqlite3


@dataclass(frozen=True)
class ActionLease:
    action_id: str
    token: str
    expires: int
    route: str


class OzmaQueueActions:
    def __init__(self, queue, *, clock=None):
        self.queue = queue
        self.path = queue.path
        self.clock = clock or queue.clock
        self._handlers = {}
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""CREATE TABLE IF NOT EXISTS ozma_action_routes(route TEXT PRIMARY KEY,tenant TEXT NOT NULL,principal TEXT NOT NULL,operation TEXT NOT NULL,version TEXT NOT NULL,package TEXT NOT NULL,capability TEXT NOT NULL,resource TEXT NOT NULL,generation INTEGER NOT NULL,enabled INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS ozma_actions(action_id TEXT PRIMARY KEY,digest TEXT NOT NULL,route TEXT NOT NULL,generation INTEGER NOT NULL,envelope TEXT NOT NULL,state TEXT NOT NULL,token TEXT,expires INTEGER NOT NULL DEFAULT 0,result TEXT,evidence TEXT,actor TEXT,created INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS ozma_action_receipts(seq INTEGER PRIMARY KEY AUTOINCREMENT,action_id TEXT NOT NULL,kind TEXT NOT NULL,actor TEXT NOT NULL,detail TEXT NOT NULL,at INTEGER NOT NULL);
            CREATE TRIGGER IF NOT EXISTS ozma_action_admission_receipt AFTER INSERT ON ozma_actions BEGIN INSERT INTO ozma_action_receipts(action_id,kind,actor,detail,at) VALUES(NEW.action_id,'admitted',coalesce(NEW.actor,''),json_object('evidence',NEW.evidence,'result',NEW.result),CAST(strftime('%s','now') AS INTEGER)*1000000000); END;
            CREATE TRIGGER IF NOT EXISTS ozma_action_state_receipt AFTER UPDATE OF state ON ozma_actions WHEN OLD.state!=NEW.state BEGIN INSERT INTO ozma_action_receipts(action_id,kind,actor,detail,at) VALUES(NEW.action_id,NEW.state,coalesce(NEW.actor,''),json_object('evidence',NEW.evidence,'result',NEW.result),CAST(strftime('%s','now') AS INTEGER)*1000000000); END;""")

    @staticmethod
    def envelope(
        action_id, route, payload, *, version=1, due=None, expires=None, generation=None
    ):
        value = {
            "version": version,
            "action_id": action_id,
            "route": route,
            "payload": payload,
        }
        if generation is not None:
            value["generation"] = generation
        if due is not None:
            value["due"] = due
        if expires is not None:
            value["expires"] = expires
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()

    def bind(
        self,
        route,
        *,
        tenant,
        principal,
        operation,
        version,
        package,
        capability,
        resource,
        validator,
        handler,
    ):
        if (
            not all(
                isinstance(x, str) and x
                for x in (
                    route,
                    tenant,
                    principal,
                    operation,
                    version,
                    package,
                    capability,
                    resource,
                )
            )
            or not callable(validator)
            or not callable(handler)
        ):
            raise ValueError("invalid route")
        with self.queue._tx() as db:
            old = db.execute(
                "SELECT tenant,principal,operation,version,package,capability,resource,generation,enabled FROM ozma_action_routes WHERE route=?",
                (route,),
            ).fetchone()
            metadata = (
                tenant,
                principal,
                operation,
                version,
                package,
                capability,
                resource,
            )
            if old and old[:7] == metadata and old[8]:
                generation = old[7]
            elif old and old[8]:
                raise ValueError("revoke route before changing metadata")
            else:
                generation = (old[7] + 1) if old else 1
            db.execute(
                "INSERT INTO ozma_action_routes VALUES(?,?,?,?,?,?,?,?,?,1) ON CONFLICT(route) DO UPDATE SET tenant=excluded.tenant,principal=excluded.principal,operation=excluded.operation,version=excluded.version,package=excluded.package,capability=excluded.capability,resource=excluded.resource,generation=excluded.generation,enabled=1",
                (route, *metadata, generation),
            )
            self._handlers[(route, generation)] = (validator, handler)
            return generation

    def revoke(self, route):
        with self.queue._tx() as db:
            db.execute(
                "UPDATE ozma_action_routes SET enabled=0,generation=generation+1 WHERE route=? AND enabled=1",
                (route,),
            )

    def admit(self, channel, *, route, generation):
        if not isinstance(route, str) or type(generation) is not int or generation < 1:
            raise ValueError("trusted route and generation required")
        item = self.queue.claim(channel)
        if item is None:
            return None
        try:

            def pairs(xs):
                d = {}
                for k, v in xs:
                    if k in d:
                        raise ValueError("duplicate JSON key")
                    d[k] = v
                return d

            obj = json.loads(item.body, object_pairs_hook=pairs)
            if (
                not isinstance(obj, dict)
                or set(obj)
                - {
                    "version",
                    "action_id",
                    "route",
                    "payload",
                    "due",
                    "expires",
                    "generation",
                }
                or not all(
                    k in obj
                    for k in ("version", "action_id", "route", "payload", "generation")
                )
                or type(obj["version"]) is not int
                or obj["version"] != 1
                or obj["route"] != route
                or obj["generation"] != generation
                or not isinstance(obj["action_id"], str)
                or not obj["action_id"]
                or any(
                    k in obj and type(obj[k]) is not int
                    for k in ("due", "expires", "generation")
                )
            ):
                raise ValueError("invalid envelope")
            raw = json.dumps(
                obj, sort_keys=True, separators=(",", ":"), allow_nan=False
            )
            digest = hashlib.sha256(raw.encode()).hexdigest()
            with self.queue._tx() as db:
                owned = db.execute(
                    "SELECT 1 FROM ozmaqueue WHERE channel=? AND id=? AND token=?",
                    (item.channel, item.message_id, item.token),
                ).fetchone()
                r = db.execute(
                    "SELECT generation,enabled FROM ozma_action_routes WHERE route=?",
                    (route,),
                ).fetchone()
                handler = self._handlers.get((route, generation))
                transport = db.execute(
                    "SELECT 1 FROM ozmaqueue WHERE channel=? AND id=? AND status='leased' AND ready>? AND (expires_ns IS NULL OR expires_ns>?)",
                    (item.channel, item.message_id, self.clock(), self.clock()),
                ).fetchone()
                if (
                    not owned
                    or not transport
                    or not r
                    or not r[1]
                    or r[0] != generation
                    or not handler
                ):
                    raise PermissionError("route or transport unavailable")
                if handler[0](obj["payload"]) is False:
                    raise ValueError("payload rejected")
                prior = db.execute(
                    "SELECT digest FROM ozma_actions WHERE action_id=?",
                    (obj["action_id"],),
                ).fetchone()
                if prior and prior[0] != digest:
                    raise ValueError("action identity conflict")
                db.execute(
                    "INSERT OR IGNORE INTO ozma_actions(action_id,digest,route,generation,envelope,state,created) VALUES(?,?,?,?,?,'ready',?)",
                    (obj["action_id"], digest, route, generation, raw, self.clock()),
                )
            self.queue.settle(item, success=True)
            return obj["action_id"]
        except Exception:
            try:
                self.queue.settle(item, success=False)
            except (ValueError, Exception):
                pass
            raise

    def start(self, action_id, *, seconds=30):
        if type(seconds) is not int or not 1 <= seconds <= 86400:
            raise ValueError("invalid lease")
        with self.queue._tx() as db:
            now = self.clock()
            row = db.execute(
                "SELECT a.route,a.generation,a.envelope,r.generation,r.enabled FROM ozma_actions a JOIN ozma_action_routes r USING(route) WHERE action_id=? AND a.state='ready'",
                (action_id,),
            ).fetchone()
            if not row or row[1] != row[3] or not row[4]:
                return None
            obj = json.loads(row[2])
            if obj.get("due", 0) > now or ("expires" in obj and obj["expires"] <= now):
                return None
            token = secrets.token_hex(24)
            exp = now + seconds * 10**9
            db.execute(
                "UPDATE ozma_actions SET state='claimed',token=?,expires=? WHERE action_id=? AND state='ready'",
                (token, exp, action_id),
            )
            return ActionLease(action_id, token, exp, row[0])

    def execute(self, lease):
        with self.queue._tx() as db:
            row = db.execute(
                "SELECT a.route,a.generation,a.envelope,a.expires,a.token,r.generation,r.enabled FROM ozma_actions a JOIN ozma_action_routes r USING(route) WHERE action_id=? AND a.state='claimed'",
                (lease.action_id,),
            ).fetchone()
            if (
                not row
                or lease.route != row[0]
                or row[4] != lease.token
                or row[3] <= self.clock()
                or row[1] != row[5]
                or not row[6]
            ):
                raise ValueError("stale lease")
            obj = json.loads(row[2])
            h = self._handlers.get((row[0], row[1]))
            if not h or ("expires" in obj and obj["expires"] <= self.clock()):
                raise ValueError("handler unavailable or expired")
            db.execute(
                "UPDATE ozma_actions SET state='running' WHERE action_id=? AND state='claimed' AND token=?",
                (lease.action_id, lease.token),
            )
        try:
            result = h[1](obj["payload"])
            state = "finished"
        except Exception as exc:
            result = {"classification": "uncertain", "error": type(exc).__name__}
            state = "uncertain"
        with self.queue._tx() as db:
            if (
                db.execute(
                    "UPDATE ozma_actions SET state=?,result=?,token=NULL WHERE action_id=? AND state IN ('running','cancel_requested') AND token=? AND expires>?",
                    (
                        state,
                        json.dumps(result, sort_keys=True, default=str),
                        lease.action_id,
                        lease.token,
                        self.clock(),
                    ),
                ).rowcount
                != 1
            ):
                raise ValueError("execution no longer owned")
        return result

    def recover(self):
        with self.queue._tx() as db:
            now = self.clock()
            db.execute(
                "UPDATE ozma_actions SET state='ready',token=NULL WHERE state='claimed' AND expires<=?",
                (now,),
            )
            db.execute(
                "UPDATE ozma_actions SET state='uncertain',token=NULL WHERE state IN ('running','cancel_requested') AND expires<=?",
                (now,),
            )

    def renew(self, lease, *, seconds=30):
        if type(seconds) is not int or not 1 <= seconds <= 86400:
            raise ValueError("invalid lease")
        with self.queue._tx() as db:
            exp = self.clock() + seconds * 10**9
            if (
                db.execute(
                    "UPDATE ozma_actions SET expires=? WHERE action_id=? AND token=? AND state IN ('claimed','running') AND expires>?",
                    (exp, lease.action_id, lease.token, self.clock()),
                ).rowcount
                != 1
            ):
                raise ValueError("stale lease")
            return ActionLease(lease.action_id, lease.token, exp, lease.route)

    def state(self, action_id):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                "SELECT state FROM ozma_actions WHERE action_id=?", (action_id,)
            ).fetchone()

    def receipts(self, action_id):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                "SELECT kind,actor,detail,at FROM ozma_action_receipts WHERE action_id=? ORDER BY seq",
                (action_id,),
            ).fetchall()

    def cancel(self, action_id, *, actor):
        with self.queue._tx() as db:
            if (
                db.execute(
                    "UPDATE ozma_actions SET state=CASE WHEN state='running' THEN 'cancel_requested' ELSE 'cancelled' END,actor=? WHERE action_id=? AND state IN ('ready','claimed','running')",
                    (actor, action_id),
                ).rowcount
                != 1
            ):
                raise ValueError("not cancellable")

    def reconcile(self, action_id, *, actor, outcome, evidence):
        if (
            outcome not in ("finished", "cancelled", "ready")
            or not isinstance(evidence, str)
            or not evidence
        ):
            raise ValueError("invalid reconciliation")
        with self.queue._tx() as db:
            if (
                db.execute(
                    "UPDATE ozma_actions SET state=?,evidence=?,actor=?,token=NULL WHERE action_id=? AND state='uncertain'",
                    (outcome, evidence, actor, action_id),
                ).rowcount
                != 1
            ):
                raise ValueError("not uncertain")
