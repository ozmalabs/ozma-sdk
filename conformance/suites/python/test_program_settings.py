import sqlite3

import pytest

from ozma_sdk.program_settings import LayoutSettings


def test_private_cas_authorization_and_restart(tmp_path):
    path = tmp_path / "settings.sqlite"
    db1 = sqlite3.connect(path)
    db2 = sqlite3.connect(path)
    grants = {"alice": {"read", "write"}, "bob": {"read", "write"}}

    def principal(session):
        return session

    def authorize(actor, action):
        return action in grants.get(actor, set())

    first = LayoutSettings(db1, principal, authorize)
    second = LayoutSettings(db2, principal, authorize)
    assert first.read("alice") == {"layout": "native", "version": 0}
    assert second.read("bob") == {"layout": "native", "version": 0}

    assert first.write("alice", "office", 0) == {"layout": "office", "version": 1}
    assert second.read("alice") == {"layout": "office", "version": 1}
    assert second.read("bob") == {"layout": "native", "version": 0}
    with pytest.raises(ValueError, match="stale"):
        second.write("alice", "docs", 0)
    assert second.write("alice", "docs", 1) == {"layout": "docs", "version": 2}

    grants["alice"].remove("read")
    with pytest.raises(PermissionError):
        second.read("alice")
    grants["alice"].add("read")
    grants["alice"].remove("write")
    with pytest.raises(PermissionError):
        first.write("alice", "native", 2)

    db1.close()
    db2.close()
    restarted = LayoutSettings(sqlite3.connect(path), principal, authorize)
    assert restarted.read("alice") == {"layout": "docs", "version": 2}


def test_layout_validation_and_exact_authorization():
    db = sqlite3.connect(":memory:")
    settings = LayoutSettings(db, lambda session: session, lambda actor, action: 1)
    with pytest.raises(PermissionError):
        settings.read("alice")

    settings = LayoutSettings(db, lambda session: session, lambda actor, action: True)
    with pytest.raises(ValueError):
        settings.write("alice", "custom", 0)
