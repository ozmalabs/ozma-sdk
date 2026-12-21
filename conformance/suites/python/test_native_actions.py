"""Black-box conformance tests for the optional native actions CLI."""

import json
import os
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("OZMA_NATIVE_ACTIONS"),
    reason="native actions executable not configured",
)


def invoke(exe, db, request):
    """Send exactly one request; never include request/response data in failures."""
    try:
        proc = subprocess.run(
            [exe, str(db)],
            input=json.dumps(request, ensure_ascii=False) + "\n",
            text=True,
            capture_output=True,
            timeout=5,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("native actions request timed out")
    assert proc.returncode == 0, "native actions process failed"
    try:
        response = json.loads(proc.stdout)
    except (ValueError, TypeError):
        pytest.fail("native actions returned invalid JSON")
    assert isinstance(response, dict) and "status" in response and "body" in response
    return response


def initialize(exe, db):
    try:
        proc = subprocess.run(
            [exe, str(db), "--init"], capture_output=True, text=True, timeout=5
        )
    except subprocess.TimeoutExpired:
        pytest.fail("native actions initialization timed out")
    assert proc.returncode == 0, "native actions initialization failed"
    try:
        response = json.loads(proc.stdout)
    except (ValueError, TypeError):
        pytest.fail("native actions initialization returned invalid JSON")
    assert response["status"] == 200


def test_native_actions_lifecycle(tmp_path):
    exe = os.environ["OZMA_NATIVE_ACTIONS"]
    db = tmp_path / "native.db"
    initialize(exe, db)
    bound = invoke(
        exe,
        db,
        {
            "operation": "bind",
            "args": {
                "route": "words",
                "tenant": "local",
                "principal": "alice",
                "resource": "notes",
            },
        },
    )
    assert bound["status"] == 200
    assert bound["body"]["generation"] == 1
    submitted = invoke(
        exe,
        db,
        {
            "operation": "submit",
            "args": {
                "route": "words",
                "generation": 1,
                "action_id": "words-1",
                "payload": {"text": "Hello 雪"},
            },
        },
    )
    assert submitted["status"] == 200
    ran = invoke(
        exe, db, {"operation": "run-once", "args": {"route": "words", "generation": 1}}
    )
    assert ran["status"] == 200
    assert ran["body"]["action_id"] == "words-1"
    assert ran["body"]["result"]["words"] == 2
    state = invoke(exe, db, {"operation": "state", "args": {"action_id": "words-1"}})
    assert state["status"] == 200 and state["body"]["state"] == "finished"
    assert state["body"]["receipts"] == ["admitted", "claimed", "running", "finished"]


def test_native_revoke_fences_admitted_action(tmp_path):
    exe = os.environ["OZMA_NATIVE_ACTIONS"]
    db = tmp_path / "revoke.db"
    initialize(exe, db)
    assert (
        invoke(
            exe,
            db,
            {
                "operation": "bind",
                "args": {
                    "route": "words",
                    "tenant": "local",
                    "principal": "alice",
                    "resource": "notes",
                },
            },
        )["status"]
        == 200
    )
    assert (
        invoke(
            exe,
            db,
            {
                "operation": "submit",
                "args": {
                    "route": "words",
                    "generation": 1,
                    "action_id": "revoked",
                    "payload": {"text": "Hello"},
                },
            },
        )["status"]
        == 200
    )
    assert (
        invoke(
            exe, db, {"operation": "admit", "args": {"route": "words", "generation": 1}}
        )["status"]
        == 200
    )
    assert (
        invoke(exe, db, {"operation": "revoke", "args": {"route": "words"}})["status"]
        == 200
    )
    start = invoke(exe, db, {"operation": "start", "args": {"action_id": "revoked"}})
    assert start["status"] == 200 and start["body"] is None


def test_native_same_lease_is_single_use(tmp_path):
    exe = os.environ["OZMA_NATIVE_ACTIONS"]
    db = tmp_path / "lease.db"
    initialize(exe, db)
    invoke(
        exe,
        db,
        {
            "operation": "bind",
            "args": {
                "route": "words",
                "tenant": "local",
                "principal": "alice",
                "resource": "notes",
            },
        },
    )
    invoke(
        exe,
        db,
        {
            "operation": "submit",
            "args": {
                "route": "words",
                "generation": 1,
                "action_id": "leased",
                "payload": {"text": "Hello 雪"},
            },
        },
    )
    assert (
        invoke(
            exe, db, {"operation": "admit", "args": {"route": "words", "generation": 1}}
        )["status"]
        == 200
    )
    lease = invoke(exe, db, {"operation": "start", "args": {"action_id": "leased"}})
    assert lease["status"] == 200 and lease["body"].get("token")
    args = lease["body"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        one, two = list(
            pool.map(
                lambda _: invoke(exe, db, {"operation": "execute", "args": args}),
                range(2),
            )
        )
    assert sorted((one["status"], two["status"])) == [200, 409]


def test_native_recovery_claimed_and_running(tmp_path):
    exe = os.environ["OZMA_NATIVE_ACTIONS"]
    db = tmp_path / "recover.db"
    initialize(exe, db)
    invoke(
        exe,
        db,
        {
            "operation": "bind",
            "args": {
                "route": "words",
                "tenant": "local",
                "principal": "alice",
                "resource": "notes",
            },
        },
    )
    invoke(
        exe,
        db,
        {
            "operation": "submit",
            "args": {
                "route": "words",
                "generation": 1,
                "action_id": "claimed",
                "payload": {"text": "Hello"},
            },
        },
    )
    assert (
        invoke(
            exe, db, {"operation": "admit", "args": {"route": "words", "generation": 1}}
        )["status"]
        == 200
    )
    invoke(exe, db, {"operation": "start", "args": {"action_id": "claimed"}})
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE ozma_actions SET expires=0 WHERE action_id=?", ("claimed",)
        )
    recovered = invoke(exe, db, {"operation": "recover", "args": {}})
    assert recovered["status"] == 200
    assert (
        invoke(exe, db, {"operation": "state", "args": {"action_id": "claimed"}})[
            "body"
        ]["state"]
        == "ready"
    )
    invoke(exe, db, {"operation": "start", "args": {"action_id": "claimed"}})
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE ozma_actions SET state='running',expires=0 WHERE action_id=?",
            ("claimed",),
        )
    assert invoke(exe, db, {"operation": "recover", "args": {}})["status"] == 200
    uncertain = invoke(
        exe, db, {"operation": "state", "args": {"action_id": "claimed"}}
    )
    assert uncertain["body"]["state"] == "uncertain"
    reconciled = invoke(
        exe,
        db,
        {
            "operation": "reconcile",
            "args": {
                "action_id": "claimed",
                "actor": "alice",
                "evidence": "verified",
                "outcome": "finished",
            },
        },
    )
    assert reconciled["status"] == 200
    assert (
        invoke(exe, db, {"operation": "state", "args": {"action_id": "claimed"}})[
            "body"
        ]["state"]
        == "finished"
    )


def test_python_action_interoperates_with_native(tmp_path):
    from ozma_sdk.ozmaqueue import OzmaQueue
    from ozma_sdk.ozmaqueue_actions import OzmaQueueActions

    exe = os.environ["OZMA_NATIVE_ACTIONS"]
    db = tmp_path / "interop.db"
    initialize(exe, db)
    queue = OzmaQueue(db)
    actions = OzmaQueueActions(queue)
    generation = actions.bind(
        "words",
        tenant="local",
        principal="alice",
        resource="notes",
        operation="text.report",
        version="1",
        package="builtin:text.report:1",
        capability="report",
        validator=lambda payload: None,
        handler=lambda payload: {"words": len(payload["text"].split())},
    )
    assert generation == 1
    assert (
        invoke(
            exe,
            db,
            {
                "operation": "submit",
                "args": {
                    "route": "words",
                    "generation": generation,
                    "action_id": "interop",
                    "payload": {"text": "Hello 雪"},
                },
            },
        )["status"]
        == 200
    )
    assert (
        actions.admit("actions:words", route="words", generation=generation)
        == "interop"
    )
    lease = actions.start("interop")
    executed = invoke(exe, db, {"operation": "execute", "args": vars(lease)})
    assert executed["status"] == 200 and executed["body"]["result"] == {
        "words": 2,
        "chars": 7,
        "bytes": 9,
        "lines": 1,
    }
    assert actions.state("interop") == ("finished",)
    # Two transport deliveries of one logical action produce one execution.
    envelope = actions.envelope(
        "from-python", "words", {"text": "Hello 🌍"}, generation=generation
    )
    request = {
        "operation": "run-once",
        "args": {"route": "words", "generation": generation},
    }
    for transport in ("first", "retry"):
        queue.enqueue("actions:words", envelope, message_id=transport)
        response = invoke(exe, db, request)
        assert response["status"] == 200
        if transport == "first":
            assert response["body"]["result"]["words"] == 2
        else:
            assert response["body"] is None
    assert [r[0] for r in actions.receipts("from-python")] == [
        "admitted",
        "claimed",
        "running",
        "finished",
    ]
