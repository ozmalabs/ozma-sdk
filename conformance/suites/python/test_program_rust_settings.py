import base64
import http.client
import json
import os
import socket
import subprocess
import time
from pathlib import Path

import pytest


@pytest.fixture
def rust_host(tmp_path):
    target = Path(
        os.environ.get(
            "CARGO_TARGET_DIR", Path(__file__).resolve().parents[3] / "rust/target"
        )
    )
    binary = Path(
        os.environ.get("OZMA_NATIVE_DELIVERY", target / "release/ozma-delivery")
    )
    if not binary.exists():
        pytest.skip("build ozma-delivery first")
    from ozma_sdk.delivery import init
    from ozma_sdk import delivery_live
    from ozma_sdk.ozmaqueue import OzmaQueue

    root = tmp_path / "host"
    init(root, 10)
    import sqlite3

    db = sqlite3.connect(root / "host.sqlite")
    delivery_live.ensure(db)
    OzmaQueue(root / "host.sqlite")
    db.commit()
    db.close()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(
        [str(binary), str(root), str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        for _ in range(100):
            if proc.poll() is not None:
                pytest.fail(proc.stderr.read().decode())
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
                conn.request("GET", "/", headers={"Host": f"127.0.0.1:{port}"})
                conn.getresponse().read()
                conn.close()
                break
            except OSError:
                time.sleep(0.05)
        yield root, port
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_rust_settings_authenticated_cas_and_isolation(rust_host):
    root, port = rust_host
    accounts = json.loads((root / "accounts.json").read_text())

    def post(user, value, expected=200):
        headers = {
            "Host": f"127.0.0.1:{port}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Ozma-Action": "1",
        }
        if user:
            headers["Authorization"] = (
                "Basic "
                + base64.b64encode(f"{user}:{accounts[user]}".encode()).decode()
            )
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", "/settings", json.dumps(value), headers)
        response = conn.getresponse()
        body = response.read()
        assert response.status == expected, body
        result = json.loads(body)
        conn.close()
        return result

    post(None, {"op": "read"}, 401)
    assert post("alice", {"op": "read"}) == {"layout": "native", "version": 0}
    assert post("alice", {"op": "write", "layout": "docs", "expected_version": 0}) == {
        "layout": "docs",
        "version": 1,
    }
    post("alice", {"op": "write", "layout": "office", "expected_version": 0}, 409)
    assert post("bob", {"op": "read"}) == {"layout": "native", "version": 0}
    post("alice", {"op": "read", "principal": "bob"}, 400)
    post("alice", {"op": "write", "layout": "bogus", "expected_version": 1}, 400)
