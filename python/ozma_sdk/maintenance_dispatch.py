"""Explicit local provider execution and operator control of queued requests."""

import argparse
import json
import os
import hashlib
import resource
import re
import stat
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .delivery import connect
from .observations import PublicationError

KEY = "name=? AND workspace=? AND pin=? AND binding=?"
JOB = KEY + " AND id=?"


def configure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS dispatch_grants(name TEXT,workspace TEXT,pin TEXT,binding TEXT,role TEXT,
        PRIMARY KEY(name,workspace,pin,binding,role)) WITHOUT ROWID""")
    db.execute("""CREATE TABLE IF NOT EXISTS dispatch_records(name TEXT,workspace TEXT,pin TEXT,binding TEXT,id INTEGER,
        operation_id TEXT UNIQUE, revision INTEGER DEFAULT 0,receipt TEXT,PRIMARY KEY(name,workspace,pin,binding,id)) WITHOUT ROWID""")
    db.execute("""CREATE VIEW IF NOT EXISTS dispatch_policy AS SELECT workspace,pin,binding,
        json_extract(definition,'$.incident.response.queue.dispatch') policy FROM incident_policy
        WHERE json_extract(definition,'$.incident.response.queue.dispatch.schema')='org.ozma.maintenance-dispatch/1' """)
    # Provider-bound jobs cannot be claimed or completed by generic workers.
    db.execute("DROP VIEW maintenance_allowed")
    db.execute("""CREATE VIEW maintenance_allowed AS SELECT name,workspace,pin,binding,lease_ms,max_attempts,retry_ms FROM maintenance_scope
      JOIN incident_response_grants USING(name,workspace,pin,binding) JOIN maintenance_limits USING(workspace,pin,binding)
      WHERE (workspace,pin,binding) NOT IN (SELECT workspace,pin,binding FROM dispatch_policy)""")
    db.execute("""CREATE VIEW IF NOT EXISTS dispatch_scope AS SELECT name,workspace,pin,binding,policy,lease_ms,max_attempts,retry_ms FROM maintenance_scope
      JOIN incident_response_grants USING(name,workspace,pin,binding) JOIN maintenance_limits USING(workspace,pin,binding)
      JOIN dispatch_policy USING(workspace,pin,binding)""")
    db.execute(
        """CREATE VIEW IF NOT EXISTS dispatch_allowed AS SELECT * FROM dispatch_scope JOIN dispatch_grants USING(name,workspace,pin,binding)"""
    )
    db.execute("""CREATE VIEW IF NOT EXISTS dispatch_info AS SELECT name,workspace,pin,binding,id,operation_id,revision,receipt,
        EXISTS(SELECT 1 FROM dispatch_allowed a WHERE a.name=r.name AND a.workspace=r.workspace AND a.pin=r.pin AND a.binding=r.binding AND role='control') can_control
        FROM dispatch_records r""")
    for event in ("UPDATE", "DELETE"):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS dispatch_revoke_{event} AFTER {event} ON incident_response_grants BEGIN
          DELETE FROM dispatch_grants WHERE name=OLD.name AND workspace=OLD.workspace AND pin=OLD.pin AND binding=OLD.binding; END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS dispatch_create AFTER INSERT ON maintenance_jobs WHEN EXISTS(
        SELECT 1 FROM dispatch_policy WHERE workspace=NEW.workspace AND pin=NEW.pin AND binding=NEW.binding) BEGIN
        INSERT INTO dispatch_records(name,workspace,pin,binding,id,operation_id) VALUES(NEW.name,NEW.workspace,NEW.pin,NEW.binding,NEW.id,lower(hex(randomblob(32)))); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS dispatch_remove AFTER DELETE ON maintenance_jobs BEGIN
        DELETE FROM dispatch_records WHERE name=OLD.name AND workspace=OLD.workspace AND pin=OLD.pin AND binding=OLD.binding AND id=OLD.id; END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS dispatch_revision AFTER UPDATE OF state ON maintenance_jobs WHEN OLD.state<>NEW.state BEGIN
        UPDATE dispatch_records SET revision=revision+1 WHERE name=OLD.name AND workspace=OLD.workspace AND pin=OLD.pin AND binding=OLD.binding AND id=OLD.id; END""")


def grant(root, principal, workspace, binding, role, enabled):
    if role not in ("control", "execute") or type(enabled) is not bool:
        raise ValueError("invalid grant")
    with closing(connect(root)) as db:
        db.execute("BEGIN IMMEDIATE")
        if enabled:
            if not db.execute(
                """INSERT OR REPLACE INTO dispatch_grants SELECT name,workspace,pin,binding,? FROM dispatch_scope WHERE name=? AND workspace=? AND binding=?""",
                (role, principal, workspace, binding),
            ).rowcount:
                raise PermissionError("missing dispatch scope")
        else:
            db.execute(
                "DELETE FROM dispatch_grants WHERE role=? AND name=? AND workspace=? AND binding=?",
                (role, principal, workspace, binding),
            )
        db.commit()


def details(db, target):
    row = db.execute(
        "SELECT operation_id,revision,receipt,can_control FROM dispatch_info WHERE "
        + JOB,
        target,
    ).fetchone()
    if not row:
        return {}
    return dict(
        operationId=row[0],
        revision=row[1],
        receipt=json.loads(row[2]) if row[2] else None,
        canControl=bool(row[3]),
    )


def admin_snapshot(root, principal, workspace, binding):
    """Return a bounded, secret-free operator view; requires a current control grant."""
    with closing(connect(root)) as db:
        db.row_factory = sqlite3.Row
        scope = (principal, workspace, binding)
        db.execute("BEGIN")
        authority, policy = _authority_control(db, scope)
        key = (principal, workspace, authority["pin"], binding)
        limit = 257
        rows = db.execute(
            """SELECT j.id,j.state,j.attempt,j.available,j.deadline,j.finished,
                      r.operation_id,r.revision,r.receipt
               FROM maintenance_jobs j JOIN dispatch_records r
                 USING(name,workspace,pin,binding,id)
               WHERE j.name=? AND j.workspace=? AND j.pin=? AND j.binding=?
               ORDER BY j.id DESC LIMIT ?""",
            (*key, limit),
        ).fetchall()
        actions = {
            "pending": ["suspend", "cancel"],
            "suspended": ["resume", "cancel"],
            "unknown": [],
            "running": [],
            "completed": [],
            "failed": [],
            "cancelled": [],
        }
        workers = []
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='worker_credentials'"
        ).fetchone():
            workers = [
                dict(worker=w, expires=t)
                for w, t in db.execute(
                    f"SELECT worker,expires FROM worker_credentials WHERE {KEY} AND expires>unixepoch() ORDER BY worker LIMIT 16",
                    key,
                )
            ]
        if (
            policy["provider"] == "remote-ledger"
            and db.execute(
                f"SELECT 1 FROM dispatch_allowed WHERE {KEY} AND role='execute'", key
            ).fetchone()
        ):
            actions["running"] = actions["unknown"] = ["stop-remote"]
        jobs = []
        for row in rows:
            state = row["state"]
            receipt = json.loads(row["receipt"]) if row["receipt"] else None
            reason = {
                "unknown": "Outcome is unresolved; reconcile before any resubmission.",
                "failed": "Provider capacity was exhausted; inspect capacity before retrying.",
                "running": "A worker lease is active; wait for completion or lease expiry.",
            }.get(state)
            jobs.append(
                {
                    "id": row["id"],
                    "state": state,
                    "attempt": row["attempt"],
                    "available": row["available"],
                    "deadline": row["deadline"],
                    "finished": row["finished"],
                    "revision": row["revision"],
                    "receipt": receipt,
                    "exception": reason,
                    "eligibleActions": actions.get(state, []),
                }
            )
        return {
            "principal": principal,
            "workspace": workspace,
            "binding": binding,
            "worker": {
                "provider": policy["provider"],
                "operation": policy["operation"],
                "evidence": policy["evidence"],
                "maxPerRun": policy["maxPerRun"],
                "maxConcurrent": policy["maxConcurrent"],
                "leaseMs": authority["lease_ms"],
                "retryMs": authority["retry_ms"],
            },
            "jobs": jobs[:256],
            "truncated": len(rows) == limit,
            "pin": authority["pin"],
            "workers": workers,
        }


def _authority_control(db, scope):
    row = db.execute(
        "SELECT * FROM dispatch_allowed WHERE role='control' AND name=? AND workspace=? AND binding=?",
        scope,
    ).fetchone()
    if not row:
        raise PermissionError("dispatch control denied")
    return row, json.loads(row["policy"])


def control(db, user, data):
    if (
        not isinstance(data, dict)
        or set(data)
        != {"principal", "workspace", "pin", "binding", "id", "revision", "action"}
        or any(
            type(data[k]) is not int or not 0 <= data[k] < 2**63
            for k in ("id", "revision")
        )
        or any(
            not isinstance(data[k], str)
            for k in ("principal", "workspace", "pin", "binding", "action")
        )
    ):
        raise PublicationError(400)
    key = (user, data["workspace"], data["pin"], data["binding"])
    db.execute("BEGIN IMMEDIATE")
    if (
        data["principal"] != user
        or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='dispatch_allowed'"
        ).fetchone()
        or not db.execute(
            "SELECT 1 FROM dispatch_allowed WHERE role='control' AND " + KEY, key
        ).fetchone()
    ):
        raise PublicationError(403)
    target = (*key, data["id"])
    return transition(db, target, data["action"], data["revision"])


def transition(db, target, action, revision):
    states = {
        "suspend": ("pending", "suspended"),
        "resume": ("suspended", "pending"),
        "cancel": ("pending", "cancelled"),
    }
    if action not in states:
        raise PublicationError(400)
    before, after = states[action]
    if not db.execute(
        f"""UPDATE maintenance_jobs SET state=?,finished=? WHERE {JOB} AND (state=? OR (state='suspended' AND ?='cancel'))
        AND EXISTS(SELECT 1 FROM dispatch_records WHERE {JOB} AND revision=?)""",
        (
            after,
            time.time_ns() // 1000000 if action == "cancel" else None,
            *target,
            before,
            action,
            *target,
            revision,
        ),
    ).rowcount:
        raise PublicationError(409)
    db.commit()
    return dict(id=target[-1], state=after, revision=revision + 1)


def _valid(receipt, desc):
    return (
        isinstance(receipt, dict)
        and set(receipt)
        == {"schema", "id", "provider", "status", "reference", "acceptedAtMs"}
        and receipt["schema"] == "org.ozma.maintenance-receipt/1"
        and receipt["id"] == desc["id"]
        and receipt["provider"] == desc["provider"]
        and receipt["status"] == "accepted"
        and isinstance(receipt["reference"], str)
        and 1 <= len(receipt["reference"]) <= 128
        and type(receipt["acceptedAtMs"]) is int
        and 0 < receipt["acceptedAtMs"] < 2**63
    )


def _authority(db, scope):
    row = db.execute(
        "SELECT * FROM dispatch_allowed WHERE role='execute' AND name=? AND workspace=? AND binding=?",
        scope,
    ).fetchone()
    if not row:
        raise PermissionError("dispatch execution denied")
    return row, json.loads(row["policy"])


def _bind(db, key, provider):
    db.execute("BEGIN IMMEDIATE")
    current, _ = _authority(db, (key[0], key[1], key[3]))
    if current["pin"] != key[2]:
        raise PermissionError("changed authority")
    db.execute(
        "CREATE TABLE IF NOT EXISTS dispatch_installations(name TEXT,workspace TEXT,pin TEXT,binding TEXT,installation TEXT NOT NULL,PRIMARY KEY(name,workspace,pin,binding)) WITHOUT ROWID"
    )
    db.execute(
        "INSERT OR IGNORE INTO dispatch_installations VALUES(?,?,?,?,?)",
        (*key, provider.installation),
    )
    if (
        db.execute(
            "SELECT installation FROM dispatch_installations WHERE " + KEY, key
        ).fetchone()[0]
        != provider.installation
    ):
        raise ValueError("provider installation changed")
    db.commit()


def run(root, principal, workspace, binding, provider):
    """One bounded pass. Unknown outcomes only permit lookup, never resubmission."""
    scope = (principal, workspace, binding)
    results = []
    with closing(connect(root)) as db:
        db.row_factory = sqlite3.Row
        row, policy = _authority(db, scope)
        key = (principal, workspace, row["pin"], binding)
        caps = dict(
            schema="org.ozma.maintenance-provider/1",
            provider=policy["provider"],
            operation=policy["operation"],
            evidence=policy["evidence"],
        )
        if provider.capabilities() != caps:
            raise ValueError("incompatible provider")
        if policy["provider"] == "remote-ledger" and provider.pin != key[2]:
            raise ValueError("provider pin mismatch")
        if policy["provider"] == "remote-ledger":
            _bind(db, key, provider)
        if (
            policy["provider"] == "ozagia-console"
            and provider.binding.get("execute") is not True
        ):
            raise PermissionError("Ozagia execution disabled")
        if (
            policy["provider"] in ("local-ledger", "remote-ledger")
            and provider.capacity != policy["receiptCapacity"]
        ):
            raise ValueError("provider capacity mismatch")
        previous = 0
        budget = provider.remaining if policy["provider"] == "remote-ledger" else None
        for _ in range(policy["maxPerRun"]):
            db.execute("BEGIN IMMEDIATE")
            current, _policy = _authority(db, scope)
            if current["pin"] != key[2]:
                raise PermissionError("pin changed")
            now = time.time_ns() // 1000000
            db.execute(
                f"UPDATE maintenance_jobs SET state='unknown',deadline=NULL WHERE {KEY} AND state='running' AND deadline<=?",
                (*key, now),
            )
            active = db.execute(
                f"SELECT count(*) FROM maintenance_jobs WHERE {KEY} AND state='running'",
                key,
            ).fetchone()[0]
            if active >= policy["maxConcurrent"]:
                db.commit()
                break
            job = db.execute(
                f"""SELECT id,attempt,state,operation_id,revision FROM maintenance_jobs JOIN dispatch_records USING(name,workspace,pin,binding,id)
                 WHERE {KEY} AND id>? AND (state='unknown' OR (state='pending' AND ?)) AND available<=? ORDER BY id LIMIT 1""",
                (
                    *key,
                    previous,
                    budget != 0,
                    now,
                ),
            ).fetchone()
            if not job:
                db.commit()
                break
            target = (*key, job["id"])
            previous = job["id"]
            unknown = job["state"] == "unknown"
            desc = dict(
                schema="org.ozma.maintenance-operation/1",
                operation=policy["operation"],
                provider=policy["provider"],
                evidence=policy["evidence"],
                pin=key[2],
                job=job["id"],
                id=job["operation_id"],
            )
            db.execute(
                f"UPDATE maintenance_jobs SET state='running',deadline=?,attempt=attempt+? WHERE {JOB}",
                (now + row["lease_ms"], int(not unknown), *target),
            )
            db.commit()
            receipt = None
            full = False
            try:
                if policy["provider"] in ("local-ledger", "remote-ledger"):
                    receipt = provider.lookup(desc["id"], descriptor=desc)
                elif unknown and policy["provider"] == "ozagia-console":
                    receipt = provider.recover(desc)
                else:
                    receipt = provider.lookup(desc["id"])
                if receipt is None and not unknown:
                    current, _policy = _authority(db, scope)
                    if (
                        current["pin"] != key[2]
                        or time.time_ns() // 1000000 >= now + row["lease_ms"]
                    ):
                        raise PermissionError("lease or grant changed")
                    if budget is not None:
                        budget -= 1
                    receipt = provider.submit(desc)
            except OverflowError:
                full = (
                    policy["provider"] in ("local-ledger", "remote-ledger")
                    and not unknown
                )
            except (OSError, ValueError, sqlite3.Error):
                receipt = None
            db.execute("BEGIN IMMEDIATE")
            current, _policy = _authority(db, scope)
            if current["pin"] != key[2]:
                raise PermissionError("pin changed")
            from .remote_provider import cancelled

            stopped = cancelled(receipt, desc)
            valid = _valid(receipt, desc) or stopped
            state = (
                "cancelled"
                if stopped
                else "completed"
                if valid
                else "failed"
                if full
                else "unknown"
            )
            finished = time.time_ns() // 1000000
            if not db.execute(
                f"""UPDATE maintenance_jobs SET state=?,deadline=NULL,finished=?,available=? WHERE {JOB} AND state='running' AND deadline>?
                AND EXISTS(SELECT 1 FROM dispatch_records WHERE {JOB} AND revision=?)""",
                (
                    state,
                    finished if valid or full else None,
                    finished if valid else finished + row["retry_ms"],
                    *target,
                    finished,
                    *target,
                    job["revision"] + 1,
                ),
            ).rowcount:
                raise ValueError("stale attempt")
            if valid:
                db.execute(
                    "UPDATE dispatch_records SET receipt=? WHERE " + JOB,
                    (json.dumps(receipt), *target),
                )
            db.commit()
            results.append(
                dict(id=job["id"], state=state, receipt=receipt if valid else None)
            )
    return results


def stop_remote(
    root,
    principal,
    workspace,
    binding,
    config,
    pin,
    job,
    revision,
    *,
    route=None,
    installation=None,
):
    """Race provider acceptance against a durable cancellation; never infer success."""
    from .remote_provider import RemoteLedger, cancelled

    scope = (principal, workspace, binding)
    target = (principal, workspace, pin, binding, job)
    with closing(connect(root)) as db:
        db.row_factory = sqlite3.Row

        def check():
            a, policy = _authority_control(db, scope)
            if (
                a["pin"] != pin
                or _authority(db, scope)[0]["pin"] != pin
                or policy["provider"] != "remote-ledger"
            ):
                raise PermissionError("remote cancellation denied")
            row = db.execute(
                f"SELECT operation_id FROM maintenance_jobs JOIN dispatch_records USING(name,workspace,pin,binding,id) WHERE {JOB} AND revision=? AND state IN ('running','unknown')",
                (*target, revision),
            ).fetchone()
            if not row:
                raise ValueError("stale cancellation")
            return policy, row[0]

        db.execute("BEGIN IMMEDIATE")
        policy, op = check()
        db.commit()
        desc = dict(
            schema="org.ozma.maintenance-operation/1",
            provider=policy["provider"],
            operation=policy["operation"],
            evidence=policy["evidence"],
            id=op,
            job=job,
            pin=pin,
        )
        from .provider_routes import RoutedLedger

        remote = (
            RoutedLedger(route, pin, policy["receiptCapacity"], installation)
            if route
            else RemoteLedger(config, pin, policy["receiptCapacity"])
        )
        remote.capabilities()
        _bind(db, target[:4], remote)
        check()
        receipt = remote.cancel(desc)
        db.execute("BEGIN IMMEDIATE")
        if check() != (policy, op):
            raise ValueError("changed job")
        state = "cancelled" if cancelled(receipt, desc) else "completed"
        db.execute(
            f"UPDATE maintenance_jobs SET state=?,deadline=NULL,finished=? WHERE {JOB}",
            (state, time.time_ns() // 1000000, *target),
        )
        db.execute(
            f"UPDATE dispatch_records SET receipt=? WHERE {JOB}",
            (json.dumps(receipt), *target),
        )
        db.commit()
        return dict(id=job, state=state, receipt=receipt)


def run_due(root, principal, workspace, binding, provider):
    """Run on the owner's persistent scheduler at the declared retry interval."""
    from .delta_scheduler import Schedule

    scope = (principal, workspace, binding)
    with closing(connect(root)) as db:
        db.row_factory = sqlite3.Row
        row, policy = _authority(db, scope)
    name = hashlib.sha256(json.dumps([*scope, row["pin"]]).encode()).hexdigest()
    schedule = Schedule(root / "dispatch-schedule.sqlite")
    schedule.register(name, row["retry_ms"] * 1000000)
    result = []

    def execute():
        result.extend(run(root, *scope, provider))

    status = schedule.run_due(
        {name: execute}, lease_ns=row["lease_ms"] * policy["maxPerRun"] * 1000000
    )
    if status.get(name) is False:
        raise RuntimeError("dispatch pass failed; inspect queue before retry")
    return result


def _limit(kind, value):
    soft, hard = resource.getrlimit(kind)
    if soft == resource.RLIM_INFINITY or value < soft:
        resource.setrlimit(kind, (value, hard))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "command",
        choices=[
            "grant",
            "revoke",
            "run",
            "due",
            "jobs",
            "admin",
            "stop-remote",
            "suspend",
            "resume",
            "cancel",
        ],
    )
    p.add_argument("root", type=Path)
    for arg in ("principal", "workspace", "binding"):
        p.add_argument("--" + arg, required=True)
    p.add_argument("--role", choices=["control", "execute"])
    p.add_argument("--ledger", type=Path)
    p.add_argument("--remote", type=Path)
    p.add_argument("--alternate", type=Path, action="append", default=[])
    p.add_argument("--installation")
    p.add_argument("--ozagia", type=Path)
    p.add_argument("--cpu-seconds", type=int, default=10)
    p.add_argument("--memory-mib", type=int, default=256)
    p.add_argument("--file-mib", type=int, default=64)
    p.add_argument("--id", type=int)
    p.add_argument("--revision", type=int)
    p.add_argument("--pin")
    args = p.parse_args()
    scope = (args.principal, args.workspace, args.binding)
    if args.alternate or args.installation:
        if (
            not args.remote
            or not args.installation
            or args.command not in ("stop-remote", "run")
        ):
            p.error("routing requires run or stop-remote, --remote and --installation")
        from .provider_routes import RoutedLedger

        route = (args.remote, *args.alternate)
    else:
        route = None
    if args.command == "stop-remote":
        if not args.remote or not args.pin or not args.id or args.revision is None:
            p.error("remote, pin, id and revision required")
        print(
            json.dumps(
                stop_remote(
                    args.root,
                    *scope,
                    args.remote,
                    args.pin,
                    args.id,
                    args.revision,
                    route=route,
                    installation=args.installation,
                )
            )
        )
        return
    if args.command in ("grant", "revoke"):
        return grant(args.root, *scope, args.role, args.command == "grant")
    if args.command == "admin":
        print(json.dumps(admin_snapshot(args.root, *scope)))
        return
    if args.command in ("run", "due"):
        if not (
            1 <= args.cpu_seconds <= 300
            and 64 <= args.memory_mib <= 4096
            and 4 <= args.file_mib <= 4096
        ):
            p.error("invalid operator resource limits")
        _limit(resource.RLIMIT_CPU, args.cpu_seconds)
        _limit(resource.RLIMIT_AS, args.memory_mib << 20)
        _limit(resource.RLIMIT_FSIZE, args.file_mib << 20)
        if sum(map(bool, (args.ledger, args.remote, args.ozagia))) != 1:
            p.error("select one provider")
        with closing(connect(args.root)) as db:
            db.row_factory = sqlite3.Row
            current, policy = _authority(db, scope)
        if policy["provider"] != (
            "remote-ledger"
            if args.remote
            else "local-ledger"
            if args.ledger
            else "ozagia-console"
        ):
            p.error("incompatible provider")
        if args.remote:
            from .remote_provider import RemoteLedger

            provider = (
                RoutedLedger(
                    route, current["pin"], policy["receiptCapacity"], args.installation
                )
                if route
                else RemoteLedger(
                    args.remote, current["pin"], policy["receiptCapacity"]
                )
            )
        elif args.ledger:
            from .maintenance_provider import LocalLedger

            provider = LocalLedger(args.ledger, policy["receiptCapacity"])
        else:
            from .maintenance_ozagia import OzagiaConsole

            if (
                args.ozagia.stat().st_mode & 0o077
                or args.ozagia.stat().st_uid != os.geteuid()
                or args.ozagia.is_symlink()
                or args.ozagia.stat().st_size > 4096
            ):
                p.error("private Ozagia binding required")
            if not stat.S_ISREG(args.ozagia.stat().st_mode):
                p.error("regular binding file required")
            binding = json.loads(args.ozagia.read_text())
            if (
                isinstance(binding, dict)
                and binding.pop("pin", current["pin"]) != current["pin"]
            ):
                p.error("wrong Ozagia pin")
            if (
                not isinstance(binding, dict)
                or set(binding) != {"port", "token", "execute"}
                or type(binding["port"]) is not int
                or not 1 <= binding["port"] <= 65535
                or not isinstance(binding["token"], str)
                or not re.fullmatch(r"[A-Za-z0-9._~-]{1,256}", binding["token"])
                or binding["execute"] is not True
            ):
                p.error("invalid Ozagia binding")
            provider = OzagiaConsole(binding)
        execute = run_due if args.command == "due" else run
        print(json.dumps(execute(args.root, *scope, provider)))
    elif args.command == "jobs":
        from .maintenance import jobs

        with closing(connect(args.root)) as db:
            print(
                json.dumps(
                    [
                        dict(
                            j,
                            **details(
                                db,
                                (
                                    args.principal,
                                    args.workspace,
                                    j["pin"],
                                    args.binding,
                                    j["id"],
                                ),
                            ),
                        )
                        for j in jobs(args.root, *scope)
                    ]
                )
            )
    else:
        with closing(connect(args.root)) as db:
            print(
                json.dumps(
                    control(
                        db,
                        args.principal,
                        dict(
                            principal=args.principal,
                            workspace=args.workspace,
                            binding=args.binding,
                            pin=args.pin,
                            id=args.id,
                            revision=args.revision,
                            action=args.command,
                        ),
                    )
                )
            )


if __name__ == "__main__":
    main()
