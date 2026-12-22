"""Native integration checks for routed provider policy validation and failover."""

import json
import os
import subprocess

import pytest
from test_provider_quorum import cluster
from test_provider_routes import Quorum, _site, _stop
from test_remote_dispatch import native_run, prepare


@pytest.mark.parametrize("policy,cooldown", [("sticky", 0), ("preferred", 30)])
def test_native_route_policy(tmp_path, policy, cooldown):
    if not os.getenv("OZMA_NATIVE_DELIVERY"):
        pytest.skip("native required")
    scope, pin = prepare(tmp_path)
    with cluster(tmp_path) as (urls, _):
        installation = "a" * 64
        authority = Quorum(urls, installation, "1" * 64, 1)
        authority.activate(pin, 64)
        site = _site(tmp_path / "site", authority, pin, 64)
        try:
            route = tmp_path / "route"
            route.write_text(
                json.dumps(
                    {
                        "schema": "org.ozma.provider-route/1",
                        "installation": installation,
                        "pin": pin,
                        "sites": [str(site[2])],
                        "policy": policy,
                        "cooldown": cooldown,
                    }
                )
            )
            route.chmod(0o600)
            assert native_run(scope, route)[0]["receipt"]["status"] == "accepted"
        finally:
            _stop(*site[:2])


@pytest.mark.parametrize(
    "policy,cooldown", [("random", 1), ("preferred", 301), (None, 0), ("sticky", True)]
)
def test_native_route_policy_rejects_invalid_values(tmp_path, policy, cooldown):
    if not os.getenv("OZMA_NATIVE_DELIVERY"):
        pytest.skip("native required")
    scope, pin = prepare(tmp_path)
    route = tmp_path / "route"
    route.write_text(
        json.dumps(
            {
                "schema": "org.ozma.provider-route/1",
                "installation": "a" * 64,
                "pin": pin,
                "sites": [str(tmp_path / "missing")],
                "policy": policy,
                "cooldown": cooldown,
            }
        )
    )
    route.chmod(0o600)
    with pytest.raises(subprocess.CalledProcessError) as failed:
        native_run(scope, route)
    assert "invalid route policy" in failed.value.stderr
