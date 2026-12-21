import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import uuid

import pytest

from test_delivery import call
from ozma_sdk.delivery import Host, admit, bundle, init


@pytest.fixture
def live_host(tmp_path):
    provider = os.environ.get("OZMA_PROJECTION_PROVIDER")
    if not provider:
        pytest.skip("OZMA_PROJECTION_PROVIDER is not set")
    binary = Path(provider)
    root = tmp_path / "host"
    init(root, 10)
    apps = json.loads(
        (Path(__file__).parents[3] / "examples/delivery/draw.json").read_text()
    )
    image = tmp_path / "draw"
    info = bundle(image, apps)
    admit(root, image, info["pin"], ["draw"], ["alice", "bob"], capabilities=["draw"])
    with Host(root, 0, projection_provider=binary) as host:
        thread = threading.Thread(target=host.serve_forever)
        thread.start()
        try:
            yield host
        finally:
            host.shutdown()
            thread.join()


def test_live_projection_delivery(live_host):
    host = live_host
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ozma_sdk.delivery",
            "projection-policy",
            str(host.root),
            "--user",
            "alice",
            "--edit",
            "--control",
        ],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    plan = call(host, "/plan?app=draw", "alice")
    revision = plan["revision"]

    def invoke(op, args, user="alice", expected=200, rev=revision):
        return call(
            host,
            "/invoke/draw",
            user,
            "POST",
            {
                "operation": op,
                "args": args,
                "principal": user,
                "revision": rev,
            },
            expected=expected,
        )

    live = invoke("live", {})
    assert {"generation", "edit", "control", "notes", "items"} <= live.keys()
    assert live["edit"] is True and live["control"] is True
    assert "value" in live["notes"] and "version" in live["notes"]
    assert all(
        {"id", "status", "paused", "version", "epoch"} <= item.keys()
        for item in live["items"]
    )

    edit_id = uuid.uuid4().hex
    edit_args = {
        "generation": live["generation"],
        "request_id": edit_id,
        "expected": live["notes"]["version"],
        "value": "héllo",
    }
    point = invoke("edit", edit_args)["point"]
    assert call(host, "/state/notes", "alice")["value"] == "héllo"
    replay = invoke("edit", edit_args)
    assert replay["replayed"] is True
    assert replay["point"] == point
    invoke("edit", {**edit_args, "value": "different"}, expected=409)
    invoke(
        "edit",
        {
            "generation": live["generation"],
            "request_id": uuid.uuid4().hex,
            "expected": live["notes"]["version"],
            "value": "stale",
        },
        expected=409,
    )

    from ozma_sdk.delta_ledger import Ledger

    Ledger(host.root / "host.sqlite").impact(point)
    current = invoke("live", {})
    assert any(item["id"] == point for item in current["items"])
    invoke(
        "control",
        {
            "generation": current["generation"],
            "request_id": uuid.uuid4().hex,
            "id": point,
            "epoch": 0,
            "expected": False,
            "paused": True,
        },
    )
    refreshed = invoke("live", {})
    assert (
        next(item for item in refreshed["items"] if item["id"] == point)["paused"]
        is True
    )
    assert (
        next(item for item in refreshed["items"] if item["id"] == point)["epoch"] == 1
    )
    invoke(
        "control",
        {
            "generation": refreshed["generation"],
            "request_id": uuid.uuid4().hex,
            "id": point,
            "epoch": 1,
            "expected": True,
            "paused": False,
        },
    )

    invoke(
        "control",
        {
            "generation": refreshed["generation"],
            "request_id": uuid.uuid4().hex,
            "id": point,
            "epoch": 0,
            "expected": False,
            "paused": True,
        },
        expected=409,
    )
    host.queue.pause("delivery.state", point)
    host.queue.resume("delivery.state", point)
    item = next(item for item in invoke("live", {})["items"] if item["id"] == point)
    assert item["epoch"] == 4

    bob = invoke("live", {}, user="bob")
    invoke(
        "edit",
        {
            "generation": bob["generation"],
            "request_id": uuid.uuid4().hex,
            "expected": bob["notes"]["version"],
            "value": "no",
        },
        user="bob",
        expected=403,
    )
    assert bob["notes"]["value"] == ""
    assert bob["items"] == []

    from concurrent.futures import ThreadPoolExecutor
    import base64
    from http.client import HTTPConnection

    accounts = json.loads((host.root / "accounts.json").read_text())
    expected_version = call(host, "/state/notes", "alice")["version"]

    def concurrent_edit(value):
        connection = HTTPConnection("127.0.0.1", host.server_port, timeout=5)
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Ozma-Action": "1",
            "Authorization": "Basic "
            + base64.b64encode(("alice:" + accounts["alice"]).encode()).decode(),
        }
        body = {
            "operation": "edit",
            "args": {
                "generation": refreshed["generation"],
                "request_id": uuid.uuid4().hex,
                "expected": expected_version,
                "value": value,
            },
            "principal": "alice",
            "revision": revision,
        }
        connection.request("POST", "/invoke/draw", json.dumps(body), headers)
        response = connection.getresponse()
        response.read()
        status = response.status
        connection.close()
        return status

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(concurrent_edit, ("one", "two")))
    assert sorted(statuses) == [200, 409]

    subprocess.run(
        [
            sys.executable,
            "-m",
            "ozma_sdk.delivery",
            "projection-policy",
            str(host.root),
            "--user",
            "alice",
        ],
        text=True,
        capture_output=True,
        check=True,
    )
    revoked_live = invoke("live", {})
    assert revoked_live["edit"] is False and revoked_live["control"] is False
    assert revoked_live["generation"] != refreshed["generation"]
    invoke(
        "edit",
        {
            "generation": revoked_live["generation"],
            "request_id": uuid.uuid4().hex,
            "expected": 0,
            "value": "revoked",
        },
        expected=403,
    )


def test_native_quota(live_host):
    host = live_host
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ozma_sdk.delivery",
            "projection-policy",
            str(host.root),
            "--user",
            "alice",
            "--edit",
            "--control",
        ],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    plan = call(host, "/plan?app=draw", "alice")
    revision = plan["revision"]
    generation = call(
        host,
        "/invoke/draw",
        "alice",
        "POST",
        {
            "operation": "live",
            "args": {},
            "principal": "alice",
            "revision": revision,
        },
    )["generation"]
    host.queue.configure("delivery.state", max_items=1)

    def invoke(args, expected=200):
        return call(
            host,
            "/invoke/draw",
            "alice",
            "POST",
            {
                "operation": "edit",
                "args": args,
                "principal": "alice",
                "revision": revision,
            },
            expected=expected,
        )

    live = invoke(
        {
            "generation": generation,
            "request_id": uuid.uuid4().hex,
            "expected": 0,
            "value": "first",
        }
    )
    first_point = live["point"]
    second_args = {
        "generation": generation,
        "request_id": uuid.uuid4().hex,
        "expected": 1,
        "value": "second",
    }
    host.queue.configure("delivery.state", max_items=1)
    invoke(second_args, expected=503)
    assert call(host, "/state/notes", "alice")["version"] == 1
    host.queue.configure("delivery.state", max_items=2)
    retry = invoke(second_args)
    assert retry["point"]

    from ozma_sdk.delta_ledger import Ledger

    Ledger(host.root / "host.sqlite").impact(first_point)
