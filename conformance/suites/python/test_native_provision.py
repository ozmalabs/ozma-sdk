"""Provision CLI conformance against a freshly initialized native host."""

import json
import os
import sqlite3
import subprocess

import pytest

from ozma_sdk.delivery import bundle, init


@pytest.mark.skipif(
    not os.environ.get("OZMA_NATIVE_DELIVERY"), reason="OZMA_NATIVE_DELIVERY is not set"
)
@pytest.mark.parametrize(
    "kind", ["notes", "markdown", "contacts", "calendar", "calculator"]
)
def test_native_provision(tmp_path, kind):
    binary = os.environ["OZMA_NATIVE_DELIVERY"]
    root = tmp_path / "host"
    init(root, 10)
    app = {"id": "notes-provision", "title": "Provision test 📚", "kind": kind}
    image = tmp_path / "bundle.ozro"
    info = bundle(image, [app])

    def cli(*args, ok=True):
        result = subprocess.run(
            [binary, "provision", *map(str, args)], capture_output=True, text=True
        )
        assert (result.returncode == 0) is ok, result.stderr
        return result

    cli("admit", root, image, "0" * 64, app["id"], ok=False)
    cli("admit", root, image, info["pin"], app["id"])
    inspected = cli("inspect", root, info["pin"], app["id"])
    assert json.loads(inspected.stdout)["id"] == app["id"]
    cli("grant", root, app["id"], info["pin"], "bob")
    with sqlite3.connect(root / "host.sqlite") as db:
        assert db.execute(
            "SELECT capability FROM grants WHERE name='bob' AND app=?", (app["id"],)
        ).fetchone() == (None,)
    cli("revoke", root, app["id"], info["pin"], "bob")
    with sqlite3.connect(root / "host.sqlite") as db:
        assert (
            db.execute(
                "SELECT 1 FROM grants WHERE name='bob' AND app=?", (app["id"],)
            ).fetchone()
            is None
        )
    cli("grant", root, app["id"], "0" * 64, "bob", ok=False)
    new = tmp_path / "new.ozro"
    pin = bundle(new, [dict(app, title="New title")])["pin"]
    cli("upgrade", root, new, pin, app["id"], "0" * 64, ok=False)
    cli("upgrade", root, new, pin, app["id"], info["pin"])
    assert (
        json.loads(cli("inspect", root, pin, app["id"]).stdout)["title"] == "New title"
    )
