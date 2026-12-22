"""Conformance checks for native workspace profile generation and plan validation."""

import json
import subprocess
import os, sqlite3, sys, pytest
from ozma_sdk.delivery import init, bundle
from test_document_composition import serve, call
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def test_generated_workspace_profiles_are_current():
    target = ROOT / "rust/crates/ozma-delivery/src/workspace-profiles.json"
    before = json.loads(target.read_text())
    subprocess.run(
        [sys.executable, str(ROOT / "tools/build_workspace_profiles.py"), "--check"],
        check=True,
    )
    assert json.loads(target.read_text()) == before
    assert set(before) == {"provider-telemetry", "freezer-dispatch"}
    assert len(before["provider-telemetry"]["resources"]) == 3


@pytest.mark.parametrize("name", ["provider-telemetry", "temperature-dispatch"])
def test_workspace(tmp_path, name):
    binary = os.getenv("OZMA_NATIVE_DELIVERY") or pytest.skip("native required")
    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "image"
    app = json.loads((ROOT / f"examples/delivery/{name}.json").read_text())[0]

    def install(path, pin, user):
        subprocess.run(
            [binary, "provision", "workspace", root, path, pin, app["id"], user],
            check=True,
        )

    pin = bundle(image, [app])["pin"]
    bad = tmp_path / "bad"
    bad_pin = bundle(bad, [dict(app, title="unexpected")])["pin"]
    with pytest.raises(subprocess.CalledProcessError):
        install(bad, bad_pin, "alice")
    with pytest.raises(subprocess.CalledProcessError):
        install(image, pin, "guest")
    install(image, pin, "alice")
    with serve(root, True) as host:
        assert (
            call(host, "/plan?app=" + app["id"] + "&surface=overview", "alice")["pin"]
            == pin
        )
    with sqlite3.connect(root / "host.sqlite") as db:
        db.execute("DELETE FROM grants WHERE name=? AND app=?", ("alice", app["id"]))
        assert db.execute(
            "SELECT count(*) FROM grants JOIN apps ON app=id WHERE pin=?", (pin,)
        ).fetchone() == (0,)
