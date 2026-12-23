import sqlite3

import pytest

from ozma_sdk.program_transition import TransitionOwner, SCHEMA
from ozma_sdk.program_queue import PendingQueue
from ozma_sdk.widget_intent import compile_tree


def records(title="Stock"):
    keys = ["send", "receive", "check"]
    nodes = [
        dict(
            id=k,
            parent=None if k == "root" else "root",
            role="window" if k == "root" else "button",
            label=title if k == "root" else k,
            visible=True,
            enabled=True,
        )
        for k in ["root", *keys]
    ]
    tasks = {
        k: dict(
            contract="org.example.transfer",
            revision="1",
            operation=k,
            permissions=["write"],
            confirmation=False,
        )
        for k in keys
    }
    actions = {
        k: {
            "when": {"status": "open"},
            "set": {"status": "open"},
            "invalidate": [],
            "adjust": {"units": n} if n else {},
        }
        for k, n in zip(keys, [-3, 3, 0])
    }
    return compile_tree(
        "stock",
        nodes,
        tasks,
        transitions=dict(
            schema=SCHEMA,
            domains={"status": ["open"]},
            initial={"status": "open"},
            forbidden=[],
            balances={"units": dict(initial=5, min=0, max=10)},
            transitions=actions,
        ),
    )


def request(data, key):
    app = data["application"]
    target = "invoke." + key
    return dict(
        appId="stock",
        revision=app["revision"],
        control=key,
        target=target,
        task=app["tasks"][target],
        arguments={},
    )


def owner(db, data, item):
    return TransitionOwner(db, data, lambda s: s, lambda *_: True, item=item)


def test_conservation_history_and_migration(tmp_path):
    db = sqlite3.connect(tmp_path / "db")
    data = records()
    a = owner(db, data, "a")
    b = owner(db, data, "b")
    steps = [("a", request(data, "send"), 0), ("b", request(data, "receive"), 0)]
    restricted = TransitionOwner(
        db,
        data,
        lambda s: s,
        lambda *_: True,
        authorize_item=lambda actor, item, op: item == "a",
    )
    with pytest.raises(PermissionError):
        restricted.execute_many("user", steps)
    with pytest.raises(ValueError):
        a.execute_many("user", steps[:1])
    assert not a.execute_many("user", [steps[0], ("b", steps[1][1], 1)])
    assert a.receipt_count("user") == 0
    assert a.execute_many("user", steps, request_id="pair")
    assert a.execute_many("user", steps, request_id="pair")
    assert a.read("user")["balances"] == {"units": 2} and b.read("user")[
        "balances"
    ] == {"units": 8}
    assert not a.execute_many("user", [(k, r, 1) for k, r, _ in steps])
    assert b.receipt_count("user") == 1
    new = owner(db, records("New stock"), "a")
    with pytest.raises(ValueError):
        new.migrate("user", a, expected_version=1, map_state=lambda _: {})
    assert new.migrate("user", a, expected_version=1, map_state=lambda state: state)
    assert (
        a.history("user")[0]["balances"]
        == new.history("user")[0]["balances"]
        == {"units": 2}
    )
    assert not a.execute("user", request(data, "check"), expected_version=1)
    db.close()


def test_lost_receipt_retry(tmp_path):
    data = records()
    db = sqlite3.connect(tmp_path / "server")
    remote = owner(db, data, "box")
    path = tmp_path / "pending"
    pending = sqlite3.connect(path)
    queue = PendingQueue(pending, lambda s: s, lambda *_: True)
    queue.enqueue(
        "u",
        data,
        request(data, "check"),
        item="box",
        expected_version=0,
        request_id="lost",
    )

    def deliver(records, req, item, version, key):
        assert item == "box" and records == data
        return remote.execute("u", req, expected_version=version, request_id=key)

    def lost(*args):
        assert deliver(*args)
        raise ConnectionError()

    with pytest.raises(ConnectionError):
        queue.replay_one("u", lost)
    pending.close()
    pending = sqlite3.connect(path)
    queue = PendingQueue(pending, lambda s: s, lambda *_: True)
    assert queue.replay_one("u", deliver) and remote.receipt_count("u") == 1
    assert queue.replay_one("u", deliver) is None
    pending.close()
    db.close()
