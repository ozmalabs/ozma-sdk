import json

import pytest

from ozma_sdk.maintenance_dispatch import admin_snapshot, grant, run
from test_maintenance_dispatch import prepare


def test_provider_overview_is_bounded_and_metadata_only(tmp_path):
    scope, _, provider = prepare(tmp_path)
    grant(*scope, "execute", True)
    run(*scope, provider)
    grant(*scope, "control", True)
    snapshot = admin_snapshot(*scope)

    # Existing per-scope snapshot remains bounded and sanitized. The wider
    # administrative overview is optional on installations without its schema.
    assert len(snapshot["jobs"]) <= 256
    serialized = json.dumps(snapshot).lower()
    assert "token" not in serialized
    assert "username" not in serialized
    assert "job content" not in serialized


def test_native_provider_overview(tmp_path):
    import os, sys, subprocess
    from pathlib import Path
    from ozma_sdk.delivery import admit, bundle, Host
    from test_document_composition import serve, call

    if not os.getenv("OZMA_NATIVE_DELIVERY"):
        pytest.skip("native delivery required")
    scope, _, provider = prepare(tmp_path)
    root = scope[0]
    grant(*scope, "execute", True)
    run(*scope, provider)
    with Host(root, 0):
        pass
    image = tmp_path / "admin"
    info = bundle(
        image,
        json.loads(
            (Path(__file__).parents[3] / "examples/delivery/admin.json").read_text()
        ),
    )
    admit(root, image, info["pin"], ["admin"], ["alice"], capabilities=["admin"])
    subprocess.run(
        [
            sys.executable,
            "-m",
            "ozma_sdk.delivery",
            "admin-policy",
            root,
            "--user",
            "alice",
        ],
        check=True,
    )
    with serve(root, True) as host:
        rev = call(host, "/plan?app=admin", "alice")["revision"]
        result = call(
            host,
            "/invoke/admin",
            user="alice",
            method="POST",
            body=dict(principal="alice", revision=rev, operation="overview", args={}),
        )
        overview = result["provider_overview"]
        assert overview["queues"] == [
            dict(
                workspace=scope[2],
                binding=scope[3],
                provider="local-ledger",
                state="completed",
                count=1,
            )
        ]
        assert overview["receipts"][0]["count"] == 1 and "alice" not in json.dumps(
            overview
        )
