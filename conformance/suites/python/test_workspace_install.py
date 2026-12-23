"""Conformance checks for native workspace profile generation and plan validation."""

import json
import subprocess
import os, sqlite3, sys, pytest
from ozma_sdk.delivery import init, bundle
from test_document_composition import serve, call
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("operations", [False, "v1", "v2", "v3", "v4", True])
def test_independent_document_admission(tmp_path, operations):
    from ozma_sdk.delivery import Package, export, encode, SCHEMA, delivery_intent

    binary = os.getenv("OZMA_NATIVE_DELIVERY") or pytest.skip("native required")
    root = tmp_path / "host"
    init(root, 10)
    source = dict(
        schema=delivery_intent.COMPOSITION,
        id="desk",
        title="Arbeit ⚡ 📝",
        surfaces=[
            dict(
                id=f"part{i}",
                role=role,
                title="Édition",
                save=dict(delivery_intent.DEFAULT_SAVE, recovery=None),
            )
            for i, role in enumerate(sorted(delivery_intent.SURFACES))
        ],
    )
    for change in ["permission", "control", "revision", "save", "surface", "valid"]:
        app, children = delivery_intent.compose_workspace(source)
        if operations is not True:
            for member, child in zip(
                app["composition"]["members"], children, strict=True
            ):
                child.update(
                    delivery_intent.records(
                        child,
                        operations=operations,
                        save_intent=child["intent"]["extensions"][
                            delivery_intent.SAVE_INTENT
                        ],
                    )
                )
                member["revision"] = child["application"]["revision"]
            app.update(delivery_intent.workspace_records(app))
        if change == "surface":
            sheet = next(
                child for child in children if child["surface"] == "spreadsheet"
            )
            sheet["application"]["tasks"]["surface.sum"] = {"operation": "delete"}
        if change == "permission":
            children[0]["application"]["tasks"]["save"]["permissions"] = ["admin"]
        if change == "control":
            children[1]["intent"]["controls"][0]["target"] = "save"
        if change == "revision":
            app["title"] = "Modified"
        if change == "save":
            children[2]["intent"]["extensions"][delivery_intent.SAVE_INTENT][
                "flushOn"
            ] = []
        image = tmp_path / change
        with Package.create(tmp_path / (change + ".db")) as pack:
            with pack.workspace(expected=pack.head) as w:
                w.put("app:desk", encode(app), kind=SCHEMA)
                for i, child in enumerate(children):
                    w.put(f"surface:desk:part{i}", encode(child), kind=SCHEMA)
            pin = export(pack, image, expected=pack.head)["pin"]
        result = subprocess.run(
            [
                binary,
                "provision",
                "workspace",
                root,
                image,
                pin,
                "desk",
                "alice",
                "--documents-only",
            ],
            capture_output=True,
        )
        assert (result.returncode == 0) == (change == "valid"), result.stderr
    with serve(root, True) as host:
        plan = call(host, "/plan?app=desk&surface=part0", "alice")
        assert len(plan["workspace"]["surfaces"]) == 4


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
