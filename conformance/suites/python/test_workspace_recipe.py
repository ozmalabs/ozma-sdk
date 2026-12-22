"""Conformance checks for native workspace recipe provisioning."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ozma_sdk.delivery import bundle, init
from test_document_composition import call, serve


ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize(
    "source_name",
    ["provider-telemetry", "temperature-dispatch", "project", None],
    ids=[
        "renamed-and-retitled",
        "temperature-dispatch",
        "project",
        "arbitrary-multi-surface",
    ],
)
def test_workspace_recipe_native_provisioning(tmp_path, source_name):
    binary = os.getenv("OZMA_NATIVE_DELIVERY") or pytest.skip("native required")
    root = tmp_path / "host"
    init(root, 10)

    if source_name:
        app = json.loads((ROOT / f"examples/delivery/{source_name}.json").read_text())[
            0
        ]
        app = {**app, "id": f"custom-{source_name}", "title": f"Custom {app['title']}"}
    else:
        app = {
            "schema": "org.ozma.workspace/1",
            "id": "custom-multi",
            "title": "Custom multi-surface workspace",
            "surfaces": [
                {"id": "overview", "title": "Overview", "role": "rich-text"},
                {"id": "ledger", "title": "Ledger", "role": "spreadsheet"},
                {"id": "history", "title": "History", "role": "presentation"},
            ],
        }

    image = tmp_path / "image"
    pin = bundle(image, [app])["pin"]
    recipe = tmp_path / "recipe.json"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ozma_sdk.workspace_recipe",
            str(image),
            pin,
            app["id"],
            str(recipe),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    digest = hashlib.sha256(recipe.read_bytes()).hexdigest()
    assert result.stdout.strip() == digest

    def provision(
        path=recipe, supplied_digest=digest, supplied_pin=pin, principal="alice"
    ):
        return subprocess.run(
            [
                binary,
                "provision",
                "workspace",
                str(root),
                str(image),
                supplied_pin,
                app["id"],
                principal,
                "--recipe",
                str(path),
                "--digest",
                supplied_digest,
            ],
            check=True,
        )

    with pytest.raises(subprocess.CalledProcessError):
        provision(supplied_digest="0" * 64)

    tampered = tmp_path / "tampered.json"
    recipe_data = json.loads(recipe.read_text())
    recipe_data["title"] = "Tampered recipe"
    tampered.write_text(json.dumps(recipe_data))
    with pytest.raises(subprocess.CalledProcessError):
        provision(
            path=tampered,
            supplied_digest=hashlib.sha256(tampered.read_bytes()).hexdigest(),
        )

    with pytest.raises(subprocess.CalledProcessError):
        provision(principal="guest")
    with pytest.raises(subprocess.CalledProcessError):
        provision(supplied_pin="0" * 64)

    for field in ("features", "resources", "policy", "summaries"):
        changed = json.loads(recipe.read_text())
        if not changed[field]:
            continue
        if field == "resources":
            changed[field].pop("app:" + app["id"])
        elif field == "features":
            changed[field].remove("trigger:revoke_workspace_parent_delete")
        else:
            changed[field][0][2] = "unrelated"
        tampered.write_text(json.dumps(changed))
        with pytest.raises(subprocess.CalledProcessError):
            provision(tampered, hashlib.sha256(tampered.read_bytes()).hexdigest())

    provision()
    with serve(root, True) as host:
        plan = call(
            host, f"/plan?app={app['id']}&surface={app['surfaces'][0]['id']}", "alice"
        )
        assert plan["pin"] == pin
        assert plan["workspace"]["id"] == app["id"]
        assert len(plan["workspace"]["surfaces"]) == len(app["surfaces"])
