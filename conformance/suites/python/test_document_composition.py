import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from ozma_sdk.delivery import Host, admit, bundle, init, validate
from ozma_sdk.delivery_intent import compose, verify, DOCUMENT_PROFILE, SURFACES
from test_delivery import call

PROJECT = json.loads(
    (Path(__file__).resolve().parents[3] / "examples/delivery/project.json").read_text()
)[0]


def test_workspace_bindings():
    from ozma_sdk.delivery_intent import compose_workspace

    parent, children = compose_workspace(PROJECT)
    validate(parent)
    reversed_source = {**PROJECT, "surfaces": list(reversed(PROJECT["surfaces"]))}
    reordered, others = compose_workspace(reversed_source)
    assert children == list(reversed(others))
    assert reordered["application"]["revision"] != parent["application"]["revision"]
    first = PROJECT["surfaces"][0]
    binding = PROJECT["bindings"][0]
    snapshot = {k: v for k, v in PROJECT.items() if k != "refreshMs"}
    prior, _ = compose_workspace(snapshot)
    assert prior["application"]["revision"] != parent["application"]["revision"]
    assert prior["intent"]["extensions"]["org.ozma.workspace-cell/1"]["when"] == "open"
    for interval in (True, 4999, 300001, "5000"):
        with pytest.raises(ValueError):
            compose_workspace(dict(PROJECT, refreshMs=interval))
    for invalid in [
        {"row": 0},
        {"column": True},
        {"source": "overview"},
        {"access": "write"},
        {"targets": ["missing"]},
        {"document": "0"},
        {"type": "formula"},
    ]:
        with pytest.raises(ValueError):
            compose_workspace({**PROJECT, "bindings": [{**binding, **invalid}]})
    for parts in [
        [first],
        [first, first],
        [first, dict(first, id="bad/path")],
        [first, dict(first, id="b", role="semantic-diagram")],
    ]:
        with pytest.raises(ValueError):
            compose_workspace({**PROJECT, "surfaces": parts})


@pytest.mark.parametrize("native", [False, True])
def test_workspace_grants(tmp_path, native):
    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "work.ozro"
    pin = bundle(image, [PROJECT])["pin"]
    with pytest.raises(ValueError):
        admit(root, image, pin, ["project"], ["alice"], capabilities=["workspace"])
    admit(
        root,
        image,
        pin,
        ["project"],
        ["alice", "bob"],
        capabilities=["workspace", "document"],
    )
    with serve(root, native) as host:
        path = "/plan?app=project"
        overview = call(host, path, "alice")
        compact = call(host, path + "&surface=overview&view=readings", "alice")
        assert compact == dict(
            principal="alice",
            pin=pin,
            app=overview["app"]["id"],
            revision=overview["revision"],
            readings=overview["readings"],
        )
        budget = call(host, path + "&surface=budget", "alice")
        assert overview["workspace"]["selected"] == "overview"
        assert budget["app"]["surface"] == "spreadsheet"
        assert not any(a["id"].startswith("surface-") for a in overview["apps"])
        target = budget["app"]["id"]
        state = "/state/" + target
        call(host, "/plan?app=" + target, "alice", expected=403)
        payload = dict(
            principal="alice",
            version=0,
            value='{"files":[]}',
            revision=overview["revision"],
        )
        call(host, state, "alice", "PUT", payload, 409)
        payload["revision"] = budget["revision"]
        assert call(host, state, "alice", "PUT", payload)["version"] == 1
        assert overview["readings"][0]["value"] is None
        assert budget["workspace"]["documentSlot"] == "primary"
        assert "readings" not in call(host, path + "&surface=design", "alice")
        other = dict(name="Original", data={"cells": [["private"]]})
        for version, (literal, expected) in enumerate(
            [
                ("42", "42"),
                ("=1+2", None),
                ("💡" * 129, None),
                (None, None),
                ("0", "0"),
            ],
            1,
        ):
            files = [other]
            if literal is not None:
                files.append(
                    dict(
                        name="Renamed",
                        slot="primary",
                        data={"cells": [[literal, "secret"]]},
                    )
                )
            call(
                host,
                state,
                "alice",
                "PUT",
                dict(payload, version=version, value=json.dumps({"files": files})),
            )
            for surface in ("overview", "briefing"):
                plan = call(host, path + "&surface=" + surface, "alice")
                assert (
                    plan["readings"][0]["value"] == expected
                    and plan["readings"][0]["version"] == version + 1
                )
                assert "secret" not in json.dumps(plan) and "private" not in json.dumps(
                    plan
                )
        assert call(host, path, "bob")["readings"][0]["value"] is None
        assert call(host, "/state/" + overview["app"]["id"], "alice")["version"] == 0
        revoke = [
            sys.executable,
            "-m",
            "ozma_sdk.delivery",
            "revoke",
            root,
            "--user",
            "alice",
            "--app",
            "project",
        ]
        subprocess.run(revoke + ["--surface", "budget"], check=True)
        assert (
            call(host, path + "&surface=overview&view=readings", "alice")["readings"]
            == []
        )
        call(host, path + "&surface=budget", "alice", expected=403)
        call(host, state, "alice", "PUT", dict(payload, version=1), 403)
        call(host, state, "alice", expected=403)
        for surface in ("overview", "briefing"):
            plan = call(host, path + "&surface=" + surface, "alice")
            assert "readings" not in plan and "Budget" not in json.dumps(plan)
        assert call(host, state, "bob")["version"] == 0
        subprocess.run(revoke, check=True)
        call(host, "/state/" + overview["app"]["id"], "alice", expected=403)
        call(host, path, "alice", expected=403)
        assert len(call(host, path, "bob")["workspace"]["surfaces"]) == 4


@pytest.mark.parametrize("role", sorted(SURFACES))
def test_surface_contract(role):
    source = dict(schema=DOCUMENT_PROFILE, id="example", title="Example", role=role)
    app = compose(source)
    validate(app)
    assert verify(app) == (role, "state.read")
    assert app["application"]["tasks"]["save"]["permissions"] == ["document"]
    for mutation in [
        {"role": "operations-overview"},
        {"role": "semantic-diagram"},
        {"script": "run"},
        {"save": None},
    ]:
        with pytest.raises(ValueError):
            compose({**source, **mutation})
    for mutation in [
        {"surface": "operations-overview"},
        {"kind": "admin"},
        {"intent": None},
    ]:
        with pytest.raises(ValueError):
            validate({**app, **mutation})


@contextmanager
def serve(root, native):
    with Host(root, 0) as h:
        if not native:
            thread = threading.Thread(target=h.serve_forever)
            thread.start()
            try:
                yield h
            finally:
                h.shutdown()
                thread.join()
            return
    binary = os.environ.get("OZMA_NATIVE_DELIVERY")
    if not binary:
        pytest.skip("OZMA_NATIVE_DELIVERY required")
    with subprocess.Popen([binary, root, "0"], stdout=subprocess.PIPE) as proc:
        try:
            url = json.loads(proc.stdout.readline())["url"]
            yield SimpleNamespace(root=root, server_port=urlsplit(url).port)
        finally:
            proc.terminate()


@pytest.mark.parametrize("native", [False, True])
def test_isolation_and_revocation(tmp_path, native):
    root = tmp_path / "host"
    init(root, 10)
    apps = json.loads(
        (
            Path(__file__).resolve().parents[3] / "examples/delivery/documents.json"
        ).read_text()
    )
    image = tmp_path / "documents.ozro"
    pin = bundle(image, apps)["pin"]
    names = [a["id"] for a in apps]
    admit(root, image, pin, names, ["alice"], capabilities=["document"])
    with serve(root, native) as host:
        for name in names:
            plan = call(host, "/plan?app=" + name, user="alice")
            verify(plan["app"])
            path = "/state/" + name
            call(host, path, user="bob", expected=403)
            assert call(host, path, user="alice")["version"] == 0
            payload = dict(
                principal="alice",
                revision=plan["revision"],
                version=0,
                value=json.dumps({"files": [dict(name=name, data=None)]}),
            )
            call(host, path, "alice", "PUT", dict(payload, revision="old"), 409)
            call(host, path, "alice", "PUT", dict(payload, principal="bob"), 403)
            call(host, path, "alice", "PUT", dict(payload, value="{}"), 400)
            assert call(host, path, "alice", "PUT", payload)["version"] == 1
            call(host, path, "alice", "PUT", payload, 409)
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute(
                "DELETE FROM grants WHERE name=? AND app=?", ("alice", names[-1])
            )
        call(host, path, "alice", "PUT", dict(payload, version=1), 403)
        call(host, path, "alice", expected=403)
        assert names[0] in call(host, "/state/" + names[0], "alice")["value"]
