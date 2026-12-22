"""Native queue and schedule administration conformance."""

import json
import os
from pathlib import Path
import subprocess
import sys
import sqlite3
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from ozma_sdk.delivery import Host, admit, bundle, init
from ozma_sdk.ozmaqueue import OzmaQueue
from test_delivery import call


@pytest.mark.skipif(
    not os.environ.get("OZMA_NATIVE_DELIVERY"), reason="OZMA_NATIVE_DELIVERY is not set"
)
def test_native_admin(tmp_path):
    binary = os.environ["OZMA_NATIVE_DELIVERY"]
    root = tmp_path / "host"
    init(root, 10)
    with Host(root, 0):
        pass

    example = Path(__file__).parents[3] / "examples/delivery/admin.json"
    image = tmp_path / "admin"
    info = bundle(image, json.loads(example.read_text()))
    admit(root, image, info["pin"], ["admin"], ["alice"], capabilities=["admin"])
    subprocess.run(
        [
            sys.executable,
            "-m",
            "ozma_sdk.delivery",
            "admin-policy",
            str(root),
            "--user",
            "alice",
        ],
        check=True,
    )

    queue = OzmaQueue(root / "host.sqlite")
    for item in ("a", "b", "x"):
        queue.enqueue(
            "other:jobs" if item == "x" else "admin:jobs", b"private", message_id=item
        )

    proc = subprocess.Popen(
        [binary, str(root), "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        line = proc.stdout.readline()
        assert line, proc.stderr.read()
        address = json.loads(line)
        url = address.get("url", line.strip())
        host = SimpleNamespace(root=root, server_port=urlsplit(url).port)

        call(host, "/plan?app=admin", user="bob", expected=403)
        plan = call(host, "/plan?app=admin", user="alice")
        revision = plan["revision"]

        def invoke(operation, args=None, user="alice", expected=200):
            return call(
                host,
                "/invoke/admin",
                method="POST",
                user=user,
                expected=expected,
                body={
                    "principal": user,
                    "revision": revision,
                    "operation": operation,
                    "args": args or {},
                },
            )

        assert invoke("overview")["permissions"] == []
        invoke("pause", {"id": "a", "epoch": 0}, expected=403)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "ozma_sdk.delivery",
                "admin-policy",
                str(root),
                "--user",
                "alice",
                "--queue",
                "--schedule",
                "--reconcile",
            ],
            check=True,
        )
        invoke("pause", {"id": "a", "epoch": 0}, user="bob", expected=403)
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute(
                "INSERT INTO grants(name,app,capability) VALUES('bob','admin','admin')"
            )
            db.execute(
                "INSERT INTO ozma_actions(action_id,digest,route,generation,envelope,state,created) VALUES('pending','private','test',1,'private','uncertain',123000000000)"
            )
        assert invoke("overview", user="bob")["permissions"] == []
        invoke("pause", {"id": "a", "epoch": 0}, user="bob", expected=403)
        action = invoke("overview")["actions"][0]
        assert action["created"] == 123
        decision = dict(
            id="pending",
            receipt=action["receipt"],
            outcome="cancelled",
            evidence="private proof",
        )
        invoke("reconcile", dict(decision, receipt=0), expected=409)
        invoke("reconcile", decision, user="bob", expected=403)
        assert invoke("reconcile", decision)["actions"][0]["state"] == "cancelled"
        invoke("reconcile", decision, expected=409)
        invoke("pause", {"id": "a", "epoch": 0})
        invoke("pause", {"id": "a", "epoch": 0}, expected=409)
        invoke("pause", {"id": "x", "epoch": 0}, expected=409)
        invoke("resume", {"id": "a", "epoch": 1})
        invoke("reorder", {"expected": ["a", "b"], "order": ["b", "a"]})
        invoke("schedule-create", {"id": "sample", "interval": 3600})
        invoke("schedule-pause", {"id": "sample", "expected": False})
        snapshot = invoke("overview", {})
        encoded = json.dumps(snapshot).lower()
        assert "private" not in encoded and "token" not in encoded
        assert [x["id"] for x in snapshot["items"]] == ["b", "a"]
        assert snapshot["schedules"][0]["paused"]
        assert snapshot["audit"][0]["operation"] == "schedule-pause"
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute("DELETE FROM grants WHERE app='admin'")
            assert not db.execute("SELECT * FROM admin_policy").fetchall()
        invoke("overview", {}, expected=403)
    finally:
        proc.terminate()
        proc.wait(timeout=5)
