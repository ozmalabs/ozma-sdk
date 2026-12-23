import base64
import http.client
import json
import threading
import pytest
from ozma_sdk.delivery import Host, init, admit, bundle, connect


@pytest.fixture
def host(tmp_path):
    root = tmp_path / "host"
    init(root, 10)
    with Host(root, 0) as h:
        thread = threading.Thread(target=h.serve_forever)
        thread.start()
        try:
            yield h
        finally:
            h.shutdown()
            thread.join()


def call(host, path="/", user=None, method="GET", body=None, expected=200, **extra):
    auth = json.loads((host.root / "accounts.json").read_text())
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "X-Ozma-Action": "1",
    }
    if user:
        headers["Authorization"] = (
            "Basic "
            + base64.b64encode((user + ":" + auth.get(user, "wrong")).encode()).decode()
        )
    headers.update(extra)
    c = http.client.HTTPConnection("127.0.0.1", host.server_port, timeout=5)
    try:
        c.request(method, path, json.dumps(body) if body is not None else None, headers)
        r = c.getresponse()
        data = r.read()
        assert r.status == expected, (r.status, data)
        assert r.getheader("Cache-Control") == "private, no-store"
        return (
            json.loads(data)
            if r.getheader("Content-Type") == "application/json"
            else data
        )
    finally:
        c.close()


def test_authenticated_program_settings(host):
    def post(user, body, expected=200):
        return call(host, '/settings', user, 'POST', body, expected)
    post(None, {'op':'read'}, 403)
    write = {'op':'write','layout':'docs','expected_version':0}
    assert post('alice',write)=={'layout':'docs','version':1}
    post('alice',write,409)
    post('alice',{'op':'read','principal':'bob'},400)
    assert post('alice',{'op':'read'})['layout']=='docs'
    assert post('bob',{'op':'read'})['layout']=='native'

def test_declarative(host, tmp_path):
    from pathlib import Path

    apps = json.loads(
        (
            Path(__file__).parents[3] / "examples/delivery/delivery-records.json"
        ).read_text()
    )
    p = tmp_path / "suite"
    info = bundle(p, apps)
    admit(
        host.root,
        p,
        info["pin"],
        ["repairs", "inventory"],
        ["alice"],
        capabilities=["records"],
    )

    def put(name, v, rows, status=200):
        return call(
            host,
            "/state/" + name,
            "alice",
            "PUT",
            dict(version=v, value=json.dumps(rows)),
            expected=status,
        )

    product = dict(id="p", product="gear", units=2)
    put("inventory", 0, [product])
    put("inventory", 1, [dict(product, units=-1)], 422)
    put("inventory", 1, [dict(product, component="other")], 422)
    put("inventory", 1, [product, dict(product, id="q", component="p")])
    put("inventory", 2, [dict(product, id="q", component="p")], 422)
    task = dict(id="x", asset="pump", stage="Open")
    put("repairs", 0, [task])
    put("repairs", 1, [dict(task, stage="Closed")], 422)
    put("repairs", 1, [dict(task, stage="In progress")])
    changes = call(host, "/changes/repairs", "alice")
    assert len(changes) == 2 and changes[1]["parents"] == [changes[0]["point"]]
    assert host.queue.counts("delivery.state") == {"ready": 4}
    call(host, "/changes/repairs", "bob", expected=403)
    with connect(host.root) as db:
        db.execute("DELETE FROM grants WHERE name='alice' AND app='repairs'")
    put("repairs", 2, [], 403)


def test_identity(host):
    for user, app in [
        (None, "calculator"),
        ("alice", "dashboard"),
        ("bob", "markdown"),
    ]:
        assert call(host, user=user)["app"]["id"] == app
    call(host, user="other", expected=401)
    call(host, "/plan?app=monitor", "bob", expected=403)
    call(host, "/invoke/monitor", "bob", "POST", expected=403)
    assert "threads" in call(host, "/invoke/monitor", "alice", "POST")
    call(
        host,
        "/invoke/monitor",
        "alice",
        "POST",
        expected=403,
        Origin="https://invalid.example",
    )
    call(
        host, "/invoke/monitor", "alice", "POST", expected=403, **{"X-Ozma-Action": "0"}
    )
    call(host, "/plan?app=notes", expected=403)
    path = "/resource/files/projects/ozma/guide/readme.txt"
    call(host, path, expected=403)
    assert call(host, path, "bob", expected=206, Range="bytes=2-5") == b"maPa"
    call(host, "/resource/files/../accounts.json", "alice", expected=404)
    call(host, path, "alice", expected=416, Range="bytes=50000-")


def test_state(host):
    body = {"version": 0, "value": "private"}
    call(host, "/state/notes", "alice", "PUT", body)
    call(host, "/state/notes", "alice", "PUT", body, expected=409)
    assert call(host, "/state/notes", "bob")["value"] == ""
    assert call(host, "/state/notes", "other.alice")["value"] == ""
    call(host, "/plan?app=dashboard", "other.alice", expected=403)
    assert call(host, "/state/markdown", "alice")["value"] == ""
    assert call(host, "/state/notes", "alice")["value"] == "private"
    assert call(host, "/invoke/report", "alice", "POST")["state"] == 4
    with connect(host.root) as db:
        assert (
            db.execute("SELECT count(*) FROM events WHERE outcome=409").fetchone()[0]
            == 1
        )


def test_manifest_cannot_grant_monitor(host, tmp_path):
    path = tmp_path / "monitor"
    info = bundle(path, [dict(id="new-monitor", kind="monitor", title="System")])
    admit(host.root, path, info["pin"], ["new-monitor"], ["bob"])
    assert call(host, "/plan?app=new-monitor", "bob")["app"]["kind"] == "monitor"
    call(host, "/invoke/new-monitor", "bob", "POST", expected=403)


def test_hot_admission(host, tmp_path):
    file = tmp_path / "app"
    name = "new"
    rel = "/".join(["nested"] * 120)
    app = dict(id=name, kind="files", title="New", files=[dict(path=rel, size=2)])
    info = bundle(file, [app], [(name, rel, b"OK")])
    path = "/resource/new/" + rel
    call(host, path, "alice", expected=403)
    with pytest.raises(ValueError):
        admit(host.root, file, "0" * 64, [name], ["alice"])
    admit(host.root, file, info["pin"], [name], ["alice"])
    assert call(host, path, "alice") == b"OK"
    call(host, path, "bob", expected=403)


def test_office_state_conformance(host, tmp_path):
    from pathlib import Path

    apps = json.loads((Path(__file__).parents[3] / "examples/delivery/office.json").read_text())
    image = tmp_path / "office"
    info = bundle(image, apps)
    names = [app["id"] for app in apps]
    admit(host.root, image, info["pin"], names, ["alice"], capabilities=["writer", "sheets", "slides", "canvas"])

    def put(app, value, version=0, user="alice", expected=200):
        return call(host, f"/state/{app}", user, "PUT", {"version": version, "value": value}, expected=expected)

    # Each distinct office capability is required; Bob has no grant even if the
    # underlying app exists. A stale version must not overwrite Alice's state.
    for app in names:
        value = json.dumps({"files": [{"name": "document", "data": "x"}]})
        put(app, value)
        put(app, value, user="bob", expected=403)
        put(app, value, expected=409)
        assert call(host, f"/state/{app}", "alice")["value"] == value
        call(host, f"/changes/{app}", "alice")
    assert host.queue.counts("delivery.state")["ready"] >= 4

    # Values larger than the legacy limit but below the office 1 MiB limit.
    large = json.dumps({"files": [{"name": "large", "data": "x" * 70000}]})
    put("writer", large, version=1)
    oversized = json.dumps({"files": [{"name": "huge", "data": "x" * 1048577}]})
    put("writer", oversized, version=2, expected=413)
    put("writer", "not json", version=2, expected=400)
    put("notes", "x" * 65537, expected=413)

    # A capability grant for one office app must not authorize another app.
    put("slides", json.dumps({"files": []}), user="bob", expected=403)
    with connect(host.root) as db:
        assert db.execute("SELECT count(*) FROM events WHERE outcome=409").fetchone()[0] >= 4
        assert db.execute("SELECT count(*) FROM delta_ledger WHERE scope LIKE '%writer%'").fetchone()[0] == 2
    reviewed=json.dumps({'files':[{'name':'draft','data':{'suggestions':[{'author':'forged','status':'accepted'}]}}]})
    put('writer',reviewed,version=2)
    with connect(host.root) as db:
        record=json.loads(db.execute("SELECT ref FROM delta_ledger WHERE scope LIKE '%writer%' ORDER BY seq DESC LIMIT 1").fetchone()[0])
        assert record['reviewSubmitter']=='alice'
