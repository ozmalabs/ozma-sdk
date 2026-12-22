import json
import os
import sqlite3
import subprocess

import pytest

from ozma_sdk.delivery import admit, bundle, init
from ozma_sdk.workspace_access import issue


def test_native_provider_metrics_uses_issued_scoped_tokens(tmp_path):
    binary = os.environ.get("OZMA_NATIVE_DELIVERY")
    if not binary:
        pytest.skip("native delivery required")
    example = json.loads(
        (
            __import__("pathlib").Path(__file__).parents[3]
            / "examples/delivery/provider-telemetry.json"
        ).read_text()
    )
    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "telemetry.ozro"
    pin = bundle(image, example)["pin"]
    subprocess.run(
        [
            binary,
            "provision",
            "workspace",
            root,
            image,
            pin,
            "provider-telemetry",
            "alice",
        ],
        check=True,
    )
    ledger = tmp_path / "provider.sqlite"
    subprocess.run(
        [
            binary,
            "provider",
            "issue",
            str(ledger),
            pin,
            "--ttl",
            "120",
            "--capacity",
            "8",
        ],
        check=True,
        capture_output=True,
    )
    grants = [
        {
            "metric": name,
            "token": issue(
                root, "alice", "provider-telemetry", "overview", name, 120, publish=True
            )[1],
        }
        for name in (
            "used-slots",
            "remaining-slots",
            "database-bytes",
            "active-credentials",
            "cancellations",
            "retired",
        )
    ]
    token_file = tmp_path / "tokens.json"
    token_file.write_text(json.dumps(grants))
    token_file.chmod(0o600)
    result = subprocess.run(
        [
            binary,
            "provider",
            "telemetry",
            str(ledger),
            str(root),
            "--tokens",
            str(token_file),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(result.stdout)["published"] == 6
    with sqlite3.connect(root / "host.sqlite") as db:
        assert dict(db.execute("SELECT binding,value FROM observations")) == {
            "used-slots": "0",
            "remaining-slots": "8",
            "active-credentials": "1",
            "cancellations": "0",
            "retired": "0",
            "database-bytes": str(ledger.stat().st_size),
        }

    from test_native_provider import NativeServer

    with NativeServer(ledger) as server:
        for name in ("cpu-ms", "rss-kib", "write-bytes"):
            grants.append(
                dict(
                    metric=name,
                    token=issue(
                        root,
                        "alice",
                        "provider-telemetry",
                        "overview",
                        name,
                        120,
                        publish=True,
                    )[1],
                )
            )
        token_file.write_text(json.dumps(grants))
        cmd = [
            binary,
            "provider",
            "telemetry",
            ledger,
            root,
            "--tokens",
            token_file,
            "--pid",
        ]
        with pytest.raises(subprocess.CalledProcessError):
            subprocess.run(cmd + [str(os.getpid())], check=True)
        assert (
            json.loads(subprocess.check_output(cmd + [str(server.process.pid)]))[
                "published"
            ]
            == 9
        )
        with sqlite3.connect(root / "host.sqlite") as db:
            assert (
                int(
                    db.execute(
                        "SELECT value FROM observations WHERE binding='rss-kib'"
                    ).fetchone()[0]
                )
                > 0
            )
    grants[0]["token"] = grants[1]["token"]
    token_file.write_text(json.dumps(grants))
    with pytest.raises(subprocess.CalledProcessError):
        subprocess.run(
            [
                binary,
                "provider",
                "telemetry",
                str(ledger),
                str(root),
                "--tokens",
                str(token_file),
            ],
            check=True,
            capture_output=True,
        )
