import sqlite3

import pytest

from ozma_sdk.program_queue import PendingQueue
from test_program_transition import generate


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
    # Offline errors leave the entry available for a later delivery attempt.
    with pytest.raises(OSError):
        queue.replay_one("bob", lambda *args: (_ for _ in ()).throw(OSError("offline")))
    assert queue.replay_one("bob", lambda *args: True) is True
    assert calls[0][0] == records and calls[0][1] == request
    db.close()
