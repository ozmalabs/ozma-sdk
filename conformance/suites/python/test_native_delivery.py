"""End-to-end delivery conformance against the native Ozma server."""

import base64
import http.client
import json
import os
from pathlib import Path
import sys
import sqlite3
import subprocess

import pytest

from ozma_sdk.delivery import Host, admit, bundle, init


@pytest.mark.skipif(
    not os.environ.get("OZMA_NATIVE_DELIVERY"), reason="OZMA_NATIVE_DELIVERY is not set"
)
def test_native_delivery(tmp_path):
    binary = os.environ["OZMA_NATIVE_DELIVERY"]
    root = tmp_path / "host"
    init(root, 10)
    with Host(root, 0):
        pass

    example = Path(__file__).parents[3] / "examples/delivery/draw.json"
    image = tmp_path / "draw"
    info = bundle(image, json.loads(example.read_text()))
    admit(root, image, info["pin"], ["draw"], ["alice"], capabilities=["draw"])
    subprocess.run(
        [
            sys.executable,
            "-m",
            "ozma_sdk.delivery",
            "projection-policy",
            str(root),
            "--user",
            "alice",
            "--edit",
            "--control",
        ],
        check=True,
    )

    proc = subprocess.Popen(
        [binary, str(root), "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    connection = None
    try:
        line = proc.stdout.readline()
        assert line, proc.stderr.read()
        address = json.loads(line)
        url = address.get("url", line.strip())
        parsed = __import__("urllib.parse", fromlist=["urlparse"]).urlparse(url)
        connection = http.client.HTTPConnection(
            parsed.hostname or "127.0.0.1", parsed.port, timeout=5
        )
        accounts = json.loads((root / "accounts.json").read_text())
        auth = (
            "Basic "
            + base64.b64encode(("alice:" + accounts["alice"]).encode()).decode()
        )

        def request(method, path, body=None, headers=None, status=200):
            h = {"Authorization": auth, "X-Ozma-Action": "1", **(headers or {})}
            data = json.dumps(body) if body is not None else None
            connection.request(method, path, data, h)
            response = connection.getresponse()
            raw = response.read()
            assert response.status == status, raw
            return response, raw

        request("GET", "/login", headers={"Authorization": ""}, status=401)
        response, raw = request("GET", "/login")
        html = raw.decode()
        assert "<html" in html.lower()
        import re

        assets = re.findall(r'(?:src|href)="(/static/[a-f0-9]{64}/[a-z0-9_.-]+)"', html)
        assert len(assets) == html.count('/static/') > 0
        assert any(asset.endswith('/command_bar.js') for asset in assets)
        for asset in assets:
            request("GET", asset)

        response, raw = request("GET", "/plan?app=draw")
        plan = json.loads(raw)
        assert plan["pin"] == info["pin"]
        revision = plan["revision"]

        def invoke(operation, args, status=200):
            _, data = request(
                "POST",
                "/invoke/draw",
                {
                    "operation": operation,
                    "args": args,
                    "principal": "alice",
                    "revision": revision,
                },
                {"Content-Type": "application/json"},
                status,
            )
            return json.loads(data)

        live = invoke("live", {})
        edit = invoke(
            "edit",
            {
                "generation": live["generation"],
                "request_id": "native-edit",
                "expected": live["notes"]["version"],
                "value": "native",
            },
        )
        assert json.loads(request("GET", "/state/notes")[1])["value"] == "native"
        request(
            "PUT",
            "/state/notes",
            {"value": "next", "version": 1},
            {"Content-Type": "application/json"},
        )
        request(
            "PUT",
            "/state/notes",
            {"value": "stale", "version": 1},
            {"Content-Type": "application/json"},
            409,
        )
        _, ranged = request(
            "GET",
            "/resource/files/projects/ozma/guide/readme.txt",
            headers={"Range": "bytes=2-10"},
            status=206,
        )
        assert ranged == b"OzmaPack resource aperture\n"[2:11]
        request(
            "GET",
            "/resource/files/projects/ozma/guide/readme.txt",
            headers={"Range": "bytes=999999-"},
            status=416,
        )
        from ozma_sdk.delta_ledger import Ledger

        ledger = Ledger(root / "host.sqlite")
        assert ledger.impact(edit["point"])
        with sqlite3.connect(root / "host.sqlite") as db:
            assert (
                db.execute(
                    "SELECT count(*) FROM ozmaqueue WHERE channel='delivery.state'"
                ).fetchone()[0]
                == 2
            )
            db.execute("DELETE FROM grants WHERE app='draw' AND name='alice'")
        invoke("live", {}, 403)
        request(
            "PUT",
            "/state/notes",
            {"value": "origin", "version": 2},
            {
                "Origin": "http://evil.invalid",
                "X-Ozma-Action": "1",
                "Content-Type": "application/json",
            },
            403,
        )
        connection.request(
            "GET", "/login", headers={"Host": "evil.invalid", "Authorization": auth}
        )
        assert connection.getresponse().status in (400, 403)
    finally:
        if connection:
            connection.close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
