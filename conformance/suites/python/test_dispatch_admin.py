import json
import pytest

from ozma_sdk.maintenance_dispatch import admin_snapshot, grant, run
from test_maintenance_dispatch import prepare


def test_admin_snapshot_requires_current_control_grant_and_is_sanitized(tmp_path):
    scope, _, provider = prepare(tmp_path)
    with pytest.raises(PermissionError):
        admin_snapshot(*scope)

    grant(*scope, "execute", True)
    assert run(*scope, provider)[0]["state"] == "completed"
    grant(*scope, "control", True)
    snapshot = admin_snapshot(*scope)
    assert snapshot["worker"]["provider"] == "local-ledger"
    assert snapshot["jobs"][0]["state"] == "completed"
    assert snapshot["jobs"][0]["receipt"]["status"] == "accepted"
    assert snapshot["jobs"][0]["eligibleActions"] == []
    serialized = json.dumps(snapshot).lower()
    assert "operationid" not in serialized
    assert "token" not in serialized
    assert "sha256" not in serialized

    grant(*scope, "control", False)
    with pytest.raises(PermissionError):
        admin_snapshot(*scope)
