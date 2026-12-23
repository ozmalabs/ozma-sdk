import sqlite3

import pytest

from ozma_sdk.program_inventory import Inventory


def fixture(tmp_path):
    path = tmp_path / "inventory.sqlite"
    db = sqlite3.connect(path)
    records = admitted()
    principals = {"alice-session": "alice", "bob-session": "bob"}
    calls = []

    def authorize(actor, operation):
        calls.append((actor, operation))
        return actor != "denied"

    return path, db, records, principals, calls, authorize


def admitted():
    from ozma_sdk.widget_intent import compile_tree

    nodes = [
        dict(
            id=k,
            parent="root" if k != "root" else None,
            role="window" if k == "root" else "button",
            label=k,
            visible=True,
            enabled=True,
        )
        for k in ("root", "verify", "archive")
    ]
    return compile_tree(
        "demo",
        nodes,
        {
            k: dict(
                contract="example",
                operation=k,
                confirmation=k == "archive",
                permissions=["inventory.write"],
                revision="1",
            )
            for k in ("verify", "archive")
        },
        resources={
            "verified": dict(
                domain="Inventory", producer="verify", consumers=["archive"]
            )
        },
    )


def req(task):
    app = admitted()["application"]
    target = "invoke." + task
    return dict(
        appId="demo",
        revision=app["revision"],
        control=task,
        target=target,
        task=app["tasks"][target],
        arguments={},
    )


def test_transitions_cas_and_restart(tmp_path):
    path, db, records, principals, _, authorize = fixture(tmp_path)
    inv = Inventory(db, records, principals.__getitem__, authorize)
    assert inv.read("alice-session") == {"version": 0, "status": "new"}
    assert inv.execute("alice-session", req("verify"), expected_version=0) is True
    assert inv.execute("alice-session", req("verify"), expected_version=1) is False
    assert inv.execute("alice-session", req("archive"), expected_version=1) is True
    assert inv.execute("alice-session", req("archive"), expected_version=2) is False
    db.close()
    db = sqlite3.connect(path)
    inv = Inventory(db, records, principals.__getitem__, authorize)
    assert inv.read("alice-session") == {"version": 2, "status": "archived"}


def test_isolation_and_denial(tmp_path):
    _, db, records, principals, calls, authorize = fixture(tmp_path)
    inv = Inventory(db, records, principals.__getitem__, authorize)
    assert inv.execute("alice-session", req("verify"), expected_version=0) is True
    assert inv.read("bob-session") == {"version": 0, "status": "new"}
    principals["denied-session"] = "denied"
    with pytest.raises(PermissionError):
        inv.execute("denied-session", req("verify"), expected_version=0)
    assert calls[-1] == ("denied", "program.verify")


def test_rejects_unadmitted_task_and_record(tmp_path):
    _, db, records, principals, _, authorize = fixture(tmp_path)
    inv = Inventory(db, records, principals.__getitem__, authorize)
    with pytest.raises(ValueError):
        inv.execute(
            "alice-session", {**req("verify"), "target": "other"}, expected_version=0
        )
    with pytest.raises(ValueError):
        inv.execute(
            "alice-session", {**req("verify"), "task": "execute"}, expected_version=0
        )
