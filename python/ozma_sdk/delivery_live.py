# SPDX-License-Identifier: MIT
"""Restricted live projection provider bridge."""

import json
import os
import selectors
import subprocess
import tempfile
import time

MAX_INPUT = 131072
MAX_OUTPUT = 262144


def ensure(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS live_policy(name TEXT PRIMARY KEY,generation INTEGER NOT NULL,edit INTEGER NOT NULL,control INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS live_receipts(name TEXT,request_id TEXT,digest TEXT,point TEXT,PRIMARY KEY(name,request_id));
    CREATE TRIGGER IF NOT EXISTS live_grants_delete AFTER DELETE ON grants WHEN OLD.app IN ('draw','notes') BEGIN
      INSERT INTO live_policy VALUES(OLD.name,1,0,0) ON CONFLICT(name) DO UPDATE SET generation=generation+1,edit=0,control=0;
    END;
    CREATE TRIGGER IF NOT EXISTS live_grants_update AFTER UPDATE ON grants WHEN OLD.app IN ('draw','notes') BEGIN
      INSERT INTO live_policy VALUES(OLD.name,1,0,0) ON CONFLICT(name) DO UPDATE SET generation=generation+1,edit=0,control=0;
    END;
    CREATE TRIGGER IF NOT EXISTS live_grants_insert AFTER INSERT ON grants WHEN NEW.app IN ('draw','notes') BEGIN
      INSERT INTO live_policy VALUES(NEW.name,1,0,0) ON CONFLICT(name) DO UPDATE SET generation=generation+1,edit=0,control=0;
    END;
    CREATE TRIGGER IF NOT EXISTS live_apps_pin_update AFTER UPDATE OF pin ON apps WHEN OLD.id IN ('notes','draw') AND NEW.pin<>OLD.pin BEGIN
      UPDATE live_policy SET generation=generation+1,edit=0,control=0;
    END;
    CREATE TRIGGER IF NOT EXISTS live_apps_delete AFTER DELETE ON apps WHEN OLD.id IN ('notes','draw') BEGIN
      UPDATE live_policy SET generation=generation+1,edit=0,control=0;
    END;
    CREATE TRIGGER IF NOT EXISTS live_apps_insert AFTER INSERT ON apps WHEN NEW.id IN ('notes','draw') BEGIN
      UPDATE live_policy SET generation=generation+1,edit=0,control=0;
    END;
    """)


def invoke(provider, root, user, pin, operation, args, workers):
    if provider is None:
        if operation == "live":
            return {
                "status": 200,
                "body": {
                    "available": False,
                    "generation": 0,
                    "edit": False,
                    "control": False,
                    "notes": None,
                    "items": [],
                },
            }
        raise PermissionError
    if (
        not os.path.isabs(provider)
        or not os.path.isfile(provider)
        or not os.access(provider, os.X_OK)
        or not os.path.isabs(str(root))
    ):
        raise PermissionError
    data = json.dumps(
        {"user": user, "pin": pin, "operation": operation, "args": args},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(data) > MAX_INPUT:
        raise OverflowError
    if not workers.acquire(False):
        raise BlockingIOError
    try:
        with tempfile.TemporaryFile() as stdin:
            stdin.write(data)
            stdin.seek(0)
            p = subprocess.Popen(
                [provider, str(root / "host.sqlite")],
                stdin=stdin,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                env={"PATH": "/usr/bin:/bin"},
            )
        out = bytearray()
        deadline = time.monotonic() + 5
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                events = sel.select(remaining)
                if not events:
                    raise TimeoutError
                chunk = os.read(p.stdout.fileno(), min(8192, MAX_OUTPUT + 1 - len(out)))
                if not chunk:
                    break
                out.extend(chunk)
                if len(out) > MAX_OUTPUT:
                    raise OverflowError
        if p.wait(timeout=max(0, deadline - time.monotonic())) != 0:
            raise ValueError
        value = json.loads(out)
        if (
            not isinstance(value, dict)
            or set(value) != {"status", "body"}
            or type(value["status"]) is not int
            or not 200 <= value["status"] <= 599
            or not isinstance(value["body"], dict)
        ):
            raise ValueError
        return value
    except Exception:
        try:
            p.kill()
            p.wait()
        except Exception:
            pass
        raise
    finally:
        workers.release()
