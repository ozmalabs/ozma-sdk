"""Native data-only workspace admission conformance."""

import os
import sqlite3
import subprocess
import pytest

from ozma_sdk.delivery import Package, SCHEMA, encode, export, init
from ozma_sdk import delivery_intent


def test_data_only_custom_workspace_and_revocation(tmp_path):
    binary = os.getenv("OZMA_NATIVE_DELIVERY") or pytest.skip("native required")
    root = tmp_path / "host"
    init(root, 10)
    source = {
        "schema": delivery_intent.COMPOSITION,
        "id": "my-data-project",
        "title": "Custom project",
        "dataContract": delivery_intent.DATA_CONTRACT["schema"],
        "surfaces": [
            {"id": "records", "role": "rich-text", "title": "Records"},
            {"id": "overview", "role": "presentation", "title": "Overview"},
        ],
        "bindings": [
            {
                "id": "records-total",
                "label": "Records",
                "source": "records",
                "targets": ["overview"],
                "access": "read",
                "type": "integer",
                "measure": "document-count",
            }
        ],
        "countPolicy": {
            "providers": ["summary"],
            "freshness": "current",
            "maxCollectionBytes": 0,
        },
    }

    def build(name, project):
        parent, children = delivery_intent.compose_workspace(source)
        parent["composition"]["bindings"] = project["bindings"]
        parent.update(delivery_intent.workspace_records(parent))
        image = tmp_path / name
        with Package.create(tmp_path / f"{name}.db") as pack:
            with pack.workspace(expected=pack.head) as workspace:
                workspace.put(f"app:{project['id']}", encode(parent), kind=SCHEMA)
                for child, member in zip(children, parent["composition"]["members"]):
                    workspace.put(
                        f"surface:{project['id']}:{member['id']}",
                        encode(child),
                        kind=SCHEMA,
                    )
            pin = export(pack, image, expected=pack.head)["pin"]
        return image, pin

    image, pin = build("good", source)

    def install(path, digest):
        return subprocess.run(
            [
                binary,
                "provision",
                "workspace",
                root,
                path,
                digest,
                source["id"],
                "alice",
                "--data-only",
            ],
            capture_output=True,
        )

    for binding in [
        dict(source["bindings"][0], access="write"),
        dict(source["bindings"][0], measure="unknown-count"),
        dict(source["bindings"][0], incident={}),
    ]:
        bad = build(
            "invalid-" + str(len(list(tmp_path.iterdir()))),
            dict(source, bindings=[binding]),
        )
        assert install(*bad).returncode != 0
    assert install(image, pin).returncode == 0
    parent, _ = delivery_intent.compose_workspace(source)
    source_app = parent["composition"]["members"][0]["target"]
    with sqlite3.connect(root / "host.sqlite") as db:
        assert db.execute(
            "select count(*) from count_sources where app=?", (source_app,)
        ).fetchone() == (1,)
        db.execute("delete from grants where name='alice' and app=?", (source["id"],))
        assert db.execute(
            "select count(*) from grants where name='alice' and capability='document'"
        ).fetchone() == (0,)


def test_project_without_recipe(tmp_path):
    import json
    from pathlib import Path
    from ozma_sdk.delivery import bundle
    from test_document_composition import serve, call

    binary = os.getenv("OZMA_NATIVE_DELIVERY") or pytest.skip("native required")
    app = json.loads(
        (
            Path(__file__).resolve().parents[3] / "examples/delivery/project.json"
        ).read_text()
    )[0]
    app["id"] = "custom-project"
    app["countPolicy"]["providers"].insert(0, "worker")
    image = tmp_path / "image"
    pin = bundle(image, [app])["pin"]
    root = tmp_path / "host"
    init(root, 10)
    subprocess.run(
        [
            binary,
            "provision",
            "workspace",
            root,
            image,
            pin,
            app["id"],
            "alice",
            "--data-only",
        ],
        check=True,
    )
    with serve(root, True) as host:
        assert (
            call(host, "/plan?app=custom-project&surface=overview", "alice")["pin"]
            == pin
        )
