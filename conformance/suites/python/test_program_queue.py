import sqlite3

import pytest

from ozma_sdk.program_queue import PendingQueue
from test_program_transition import generate
from test_program_transfer import (
    records as transfer_records,
    request as transfer_request,
    owner,
)


def test_queue_restart_denial_isolation_conflict_and_retry(tmp_path):
    path = tmp_path / "pending.sqlite"
    records = generate("orders")
    app = records["application"]
    request = dict(
        appId=app["app_id"],
        revision=app["revision"],
        control="reserve",
        target="invoke.reserve",
        task=app["tasks"]["invoke.reserve"],
        arguments={},
    )
    db = sqlite3.connect(path)
    identity = lambda session: session
    authorize = lambda actor, action: actor != "denied"
    queue = PendingQueue(db, identity, authorize)
    with pytest.raises(PermissionError):
        queue.enqueue(
            "denied", records, request, item="item", expected_version=0, request_id="r1"
        )
    queue.enqueue(
        "alice", records, request, item="item", expected_version=0, request_id="r1"
    )
    queue.enqueue(
        "bob", records, request, item="item", expected_version=0, request_id="r2"
    )
    db.close()
    db = sqlite3.connect(path)
    queue = PendingQueue(db, identity, authorize)
    calls = []

    def stale(*args):
        calls.append(args)
        return False

    assert queue.replay_one("alice", stale) is False
    assert queue.replay_one("alice", stale) is None
    assert queue.conflicts("alice")[0]["request"] == request
    assert not queue.acknowledge("bob", "r1")
    assert queue.acknowledge("alice", "r1") and not queue.conflicts("alice")
    with pytest.raises(OSError):
        queue.replay_one("bob", lambda *args: (_ for _ in ()).throw(OSError("offline")))
    assert queue.replay_one("bob", lambda *args: True) is True
    assert calls[0][0] == records and calls[0][1] == request
    db.close()


def test_offline_atomic_batch_restart_and_lost_receipt(tmp_path):
    data = transfer_records()
    server = sqlite3.connect(tmp_path / "server")
    remote = owner(server, data, "send")
    path = tmp_path / "queue"
    pending = sqlite3.connect(path)
    queue = PendingQueue(pending, lambda s: s, lambda *_: True)
    steps = [
        ("send", transfer_request(data, "send"), 0),
        ("receive", transfer_request(data, "receive"), 0),
    ]
    queue.enqueue_many("u", data, steps, request_id="batch")
    with pytest.raises(ValueError):
        queue.enqueue_many(
            "u", data, [("send", transfer_request(data, "send"), 0)], request_id="bad"
        )
    pending.close()
    pending = sqlite3.connect(path)
    queue = PendingQueue(pending, lambda s: s, lambda *_: True)

    def deliver(records, steps, key):
        return remote.execute_many("u", steps, request_id=key)

    def lost(*args):
        assert deliver(*args)
        raise ConnectionError("receipt lost")

    with pytest.raises(ConnectionError):
        queue.replay_one("u", lost)
    pending.close()
    pending = sqlite3.connect(path)
    queue = PendingQueue(pending, lambda s: s, lambda *_: True)
    assert queue.replay_one("u", deliver) is True
    assert remote.receipt_count("u") == 1
    assert remote.read("u")["balances"] == {"units": 2}
    queue = PendingQueue(pending, lambda s: s, lambda *_: True, max_entries=1)
    reverse = [("receive", steps[0][1], 0), ("send", steps[1][1], 0)]
    queue.enqueue_many("u", data, reverse, request_id="old")
    assert queue.replay_one("u", deliver) is False
    fresh = [(item, req, 1) for item, req, _ in reverse]
    for actor, proposed in [("other", fresh), ("u", reverse), ("u", fresh[:1])]:
        with pytest.raises(ValueError):
            queue.replace_conflict(actor, "old", data, proposed, request_id="new")
    assert queue.conflicts("u")[0]["request_id"] == "old"
    assert queue.replace_conflict("u", "old", data, fresh, request_id="new")
    assert not queue.conflicts("u") and queue.replay_one("u", deliver)
    assert remote.read("u")["balances"] == {"units": 5}
    pending.close()
    server.close()
