import sqlite3

import pytest

from ozma_sdk.program_settings import LayoutSettings
from ozma_sdk.program_sync import LayoutClient, LayoutSettingsService


def setup_service():
    db = sqlite3.connect(":memory:")
    sessions = {"device-a": "alice", "device-b": "alice", "denied": "mallory"}
    settings = LayoutSettings(
        db,
        lambda session: sessions.get(session),
        lambda principal, action: principal == "alice",
    )
    service = LayoutSettingsService(settings)
    return service


def test_two_devices_cas_keeps_pending_choice_on_conflict():
    service = setup_service()
    first = LayoutClient(lambda request: service.handle("device-a", request))
    second = LayoutClient(lambda request: service.handle("device-b", request))
    assert first.refresh() == {"layout": "native", "version": 0}
    assert second.refresh() == {"layout": "native", "version": 0}
    assert first.choose("office") == {"layout": "office", "version": 1}

    with pytest.raises(ValueError, match="stale"):
        second.choose("docs")
    assert second.layout == "office" and second.version == 1
    assert second.pending == "docs"
    with pytest.raises(ValueError, match="pending"):
        second.choose("native")

    # Explicitly resolving the pending choice against the latest version succeeds.
    assert second.resolve(keep_local=True) == {"layout": "docs", "version": 2}
    with pytest.raises(ValueError, match="stale"):
        first.choose("native")
    assert first.resolve(keep_local=False) == {"layout": "docs", "version": 2}


def test_restart_reads_persisted_choice_and_denial():
    db = sqlite3.connect(":memory:")
    sessions = {"ok": "alice", "no": "bob"}
    settings = LayoutSettings(
        db, lambda session: sessions.get(session), lambda p, a: p == "alice"
    )
    service = LayoutSettingsService(settings)
    client = LayoutClient(lambda request: service.handle("ok", request))
    client.refresh()
    client.choose("docs")

    restarted = LayoutClient(lambda request: service.handle("ok", request))
    assert restarted.refresh() == {"layout": "docs", "version": 1}
    with pytest.raises(PermissionError):
        service.handle("no", {"op": "read"})
    with pytest.raises(ValueError):
        service.handle("ok", {"op": "read", "principal": "alice"})


def test_session_is_not_part_of_payload():
    seen = []
    service = setup_service()

    def exchange(request):
        seen.append(request)
        return service.handle("device-a", request)

    client = LayoutClient(exchange)
    client.refresh()
    client.choose("office")
    assert all("session" not in request and "token" not in request for request in seen)
