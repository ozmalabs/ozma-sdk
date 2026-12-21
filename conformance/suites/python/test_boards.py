import sqlite3

import pytest

from ozma_sdk import delivery_boards
from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.ozmaqueue import OzmaQueue


def document(x=0):
    return {
        "nodes": [{"id": "n", "x": x, "y": 0, "w": 10, "h": 10}],
        "edges": [],
        "ink": [],
    }


def test_collaborative_boards_and_atomic_outbox(tmp_path):
    path = str(tmp_path / "boards.sqlite")
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("CREATE TABLE grants (name TEXT, app TEXT, capability TEXT)")
    db.executemany(
        "INSERT INTO grants VALUES(?,?,?)",
        [("alice", "draw", "draw"), ("bob", "draw", "draw")],
    )
    Ledger(path)
    q = OzmaQueue(path)
    call = lambda user, op, args: delivery_boards.invoke(
        db, user, "draw", op, args, queue=q
    )

    created = call("alice", "create", {"title": "Sketch", "doc": document()})
    ident = created["id"]
    with pytest.raises(delivery_boards.BoardError) as exc:
        call("bob", "read", {"id": ident})
    assert exc.value.status == 403

    call("alice", "share", {"id": ident, "user": "bob", "allow": True})
    saved = call("bob", "save", {"id": ident, "version": 1, "doc": document(5)})
    assert saved["version"] == 2
    with pytest.raises(delivery_boards.BoardError) as exc:
        call("bob", "save", {"id": ident, "version": 1, "doc": document(6)})
    assert exc.value.status == 409

    history = call("bob", "history", {"id": ident})["changes"]
    assert history[0]["version"] == 2
    assert call("bob", "read", {"id": ident, "version": 1})["doc"] == document()
    point_row = db.execute(
        "SELECT parents FROM delta_ledger WHERE point=?", (history[0]["point"],)
    ).fetchone()
    import json

    assert json.loads(point_row[0]) == [history[1]["point"]]

    call("alice", "share", {"id": ident, "user": "bob", "allow": False})
    with pytest.raises(delivery_boards.BoardError) as exc:
        call("bob", "read", {"id": ident})
    assert exc.value.status == 403
    assert (
        db.execute(
            "SELECT count(*) FROM ozmaqueue WHERE channel='board.changed'"
        ).fetchone()[0]
        == 2
    )

    for bad in ("https://evil.test", "javascript:alert(1)"):
        with pytest.raises(delivery_boards.BoardError) as exc:
            delivery_boards.invoke(
                db, bad, "draw", "create", {"title": "x", "doc": document()}, queue=q
            )
        assert exc.value.status == 403

    class BrokenQueue:
        def enqueue(self, *args, **kwargs):
            raise RuntimeError("outbox unavailable")

    with pytest.raises(RuntimeError):
        delivery_boards.invoke(
            db,
            "alice",
            "draw",
            "create",
            {"title": "rollback", "doc": document()},
            queue=BrokenQueue(),
        )
    assert (
        db.execute("SELECT count(*) FROM boards WHERE title='rollback'").fetchone()[0]
        == 0
    )
    assert db.execute("SELECT count(*) FROM board_revisions").fetchone()[0] == 2
    q.drain("board.changed")
    assert (
        db.execute(
            "SELECT count(*) FROM ozmaqueue_policy WHERE channel='board.changed' AND state='draining'"
        ).fetchone()[0]
        == 1
    )
    db.close()
