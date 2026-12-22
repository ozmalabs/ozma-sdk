import json
import os
import sqlite3
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from ozma_sdk.delivery import Host, admit, bundle, init, validate
from ozma_sdk.delivery_intent import compose, verify, DOCUMENT_PROFILE, SURFACES
from test_delivery import call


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
