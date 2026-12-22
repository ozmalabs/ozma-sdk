import pytest

from ozma_sdk.widget_archive import DocumentStore
from ozma_sdk.widget_replication import ReplicaPair


def test_replication_preserves_delta_history(tmp_path):
    from ozma_sdk.widget_history import History

    with (
        DocumentStore(tmp_path / "a", "alice", "app") as left,
        DocumentStore(tmp_path / "b", "alice", "app") as right,
    ):
        History(left).commit(
            "doc",
            {"type": "document", "revision": 1, "paragraphs": []},
            0,
            lambda *_: True,
        )
        pair = ReplicaPair(
            left,
            right,
            ["doc"],
            authorize=lambda *_: True,
            conflict_dir=tmp_path / "conflicts",
        )
        assert pair.tick() == "history-required"
        assert right.load("doc") is None


def test_reconnect_presence_and_divergence(tmp_path):
    with (
        DocumentStore(tmp_path / "left", "alice", "app") as left,
        DocumentStore(tmp_path / "right", "alice", "app") as right,
    ):
        now = 0
        denied = None
        pair = ReplicaPair(
            left,
            right,
            ["a"],
            authorize=lambda p, a, action, side, key: action != denied,
            conflict_dir=tmp_path / "conflicts",
            clock=lambda: now,
        )
        model = {"type": "table", "revision": 1, "columns": ["A"], "rows": [["1"]]}
        left.save("a", model, 0)
        pair.heartbeat(0, "a")
        assert pair.present(1, "a")
        assert pair.tick(connected=False) == "offline" and right.load("a") is None
        assert pair.tick() == "applied" and pair.tick() == "idle"
        now = 16
        assert not pair.present(1, "a")
        right.save("a", dict(model, revision=2), 1)
        denied = "import"
        with pytest.raises(PermissionError):
            pair.tick()
        assert left.load("a")["version"] == 1
        denied = None
        now += 5
        assert pair.tick() == "applied"
        for store, value in [(left, "x"), (right, "y")]:
            store.save("a", dict(model, revision=3, rows=[[value]]), 2)
        now += 5
        assert pair.tick() == "conflict" and left.load("a") != right.load("a")
