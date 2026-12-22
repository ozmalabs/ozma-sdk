import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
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
    for invalid in [
        dict(providers=[]),
        dict(providers=["worker", "worker"]),
        dict(providers=["remote"]),
        dict(maxCollectionBytes=True),
        dict(maxCollectionBytes=-1),
        dict(freshness="stale"),
    ]:
        with pytest.raises(ValueError):
            compose_workspace(
                dict(PROJECT, countPolicy={**PROJECT["countPolicy"], **invalid})
            )
    with pytest.raises(ValueError):
        compose_workspace(dict(PROJECT, notifyOnSave="public"))
    with pytest.raises(ValueError):
        compose_workspace(dict(PROJECT, watchReadings="unbounded"))
    snapshot = {
        k: v
        for k, v in PROJECT.items()
        if k not in ("refreshMs", "notifyOnSave", "watchReadings")
    }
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
def test_collection_measures(tmp_path, native):
    from ozma_sdk.delivery_intent import compose_workspace

    slides = PROJECT["bindings"][1]
    docs = dict(slides, id="docs", measure="document-count", label="Decks")
    for change in [
        dict(source="budget"),
        dict(row=2),
        dict(measure="eval"),
        dict(type="literal-text"),
    ]:
        with pytest.raises(ValueError):
            compose_workspace(dict(PROJECT, bindings=[dict(slides, **change)]))
    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "counts.ozro"
    pin = bundle(image, [dict(PROJECT, bindings=[slides, docs])])["pin"]
    admit(
        root, image, pin, ["project"], ["alice"], capabilities=["workspace", "document"]
    )
    with serve(root, native) as host:
        path = "/plan?app=project&surface=overview&view=readings&since="
        source = call(host, "/plan?app=project&surface=briefing", "alice")
        assert "documentSlot" not in source["workspace"]
        current = call(host, path + "initial", "alice")
        assert [r["value"] for r in current["readings"]] == [0, 0]
        for version, (data, expected) in enumerate(
            [
                (
                    [{"slides": [{"title": "private"}, {}]}, None, {"slides": [{}]}],
                    [3, 3],
                ),
                ([{"slides": [1]}], [None, 1]),
                ([], [0, 0]),
            ]
        ):
            files = [dict(name="secret", data=d) for d in data]
            payload = dict(
                principal="alice",
                revision=source["revision"],
                version=version,
                value=json.dumps(dict(files=files)),
            )
            call(host, "/state/" + source["app"]["id"], "alice", "PUT", payload)
            current = call(host, path + current["cursor"], "alice")
            assert [r["value"] for r in current["readings"]] == expected
            assert all(r["type"] == "integer" for r in current["readings"])
            assert "private" not in json.dumps(current) and "secret" not in json.dumps(
                current
            )
            assert call(host, path + current["cursor"], "alice", expected=204) == b""


def test_workspace_provider_revision():
    from ozma_sdk.delivery_intent import DATA_REVISION, compose_workspace

    parent, _ = compose_workspace(PROJECT)
    assert parent["composition"]["dataRevision"] == DATA_REVISION
    legacy = {
        k: v for k, v in PROJECT.items() if k not in ("dataContract", "countPolicy")
    }
    objects = PROJECT["bindings"][-1]
    for invalid in (
        legacy,
        dict(PROJECT, countProviders=["unknown", "collection"]),
        dict(PROJECT, dataContract="org.ozma.data.workspace/2"),
        dict(PROJECT, bindings=[dict(objects, source="budget")]),
        dict(PROJECT, bindings=[dict(objects, field="private")]),
    ):
        with pytest.raises(ValueError):
            compose_workspace(invalid)
    old, _ = compose_workspace(dict(legacy, bindings=PROJECT["bindings"][:2]))
    assert "dataRevision" not in old["composition"]
    validate(old)


@pytest.mark.parametrize("native", [False, True])
def test_canvas_provider(tmp_path, native):
    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "canvas.ozro"
    pin = bundle(image, [PROJECT])["pin"]
    admit(
        root, image, pin, ["project"], ["alice"], capabilities=["workspace", "document"]
    )
    with serve(root, native) as host:
        path = "/plan?app=project&surface=briefing&view=readings&since="
        source = call(host, "/plan?app=project&surface=design", "alice")
        current = call(host, path + "initial", "alice")
        assert current["readings"][1]["value"] == 0
        for version, (items, expected) in enumerate(
            [([{"text": "private"}, {"visible": False}], 2), ([1], None), ([], 0)]
        ):
            payload = dict(
                principal="alice",
                revision=source["revision"],
                version=version,
                value=json.dumps(
                    {"files": [dict(name="secret", data={"items": items})]}
                ),
            )
            call(host, "/state/" + source["app"]["id"], "alice", "PUT", payload)
            current = call(host, path + current["cursor"], "alice")
            assert current["readings"][1]["value"] == expected
            assert "private" not in json.dumps(current) and "secret" not in json.dumps(
                current
            )
            assert call(host, path + current["cursor"], "alice", expected=204) == b""


@pytest.mark.parametrize("native", [False, True])
def test_summary_interop_and_fallback(tmp_path, native):
    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "work.ozro"
    pin = bundle(image, [PROJECT])["pin"]
    admit(
        root,
        image,
        pin,
        ["project"],
        ["alice", "bob"],
        capabilities=["workspace", "document"],
    )
    path = "/plan?app=project&surface=overview&view=readings"

    def read(host, user="alice"):
        return call(host, path, user)["readings"][1]

    with serve(root, native) as host:
        assert read(host)["provider"] == "collection"
        source = call(host, "/plan?app=project&surface=briefing", "alice")
        state = "/state/" + source["app"]["id"]
        payload = dict(
            principal="alice",
            revision=source["revision"],
            version=0,
            value=json.dumps({"files": [dict(name="Deck", data={"slides": [{}, {}]})]}),
        )
        call(host, state, "alice", "PUT", payload)
        call(host, state, "alice", "PUT", payload, 409)
        assert read(host)["provider"] == "summary"
    with serve(root, not native) as host:
        current = read(host)
        assert current["value"] == 2 and current["provider"] == "summary"
        assert read(host, "bob")["value"] == 0
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute(
                "DELETE FROM grants WHERE name=? AND app=?",
                ("alice", source["app"]["id"]),
            )
        assert [r["source"] for r in call(host, path, "alice")["readings"]] == [
            "budget"
        ]
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute(
                "INSERT INTO grants VALUES(?,?,?)",
                ("alice", source["app"]["id"], "document"),
            )
        for column in ("version", "point", "revision", "pin"):
            with sqlite3.connect(root / "host.sqlite") as db:
                old = db.execute("SELECT " + column + " FROM count_summary").fetchone()[
                    0
                ]
                db.execute(
                    "UPDATE count_summary SET " + column + "=?, total=999", ("stale",)
                )
            assert read(host) == dict(current, provider="collection")
            with sqlite3.connect(root / "host.sqlite") as db:
                db.execute("UPDATE count_summary SET " + column + "=?, total=2", (old,))
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute("DELETE FROM count_summary")
        assert read(host) == dict(current, provider="collection")


@pytest.mark.parametrize("native", [False, True])
def test_collection_only_workspace(tmp_path, native):
    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "work.ozro"
    source = {k: v for k, v in PROJECT.items() if k != "countPolicy"}
    pin = bundle(image, [source])["pin"]
    admit(
        root, image, pin, ["project"], ["alice"], capabilities=["workspace", "document"]
    )
    with serve(root, native) as host:
        app = call(host, "/plan?app=project&surface=briefing", "alice")
        call(
            host,
            "/state/" + app["app"]["id"],
            "alice",
            "PUT",
            dict(
                principal="alice",
                revision=app["revision"],
                version=0,
                value='{"files":[]}',
            ),
        )
        reading = call(host, "/plan?app=project", "alice")["readings"][1]
        assert reading["value"] == 0 and "provider" not in reading
    with sqlite3.connect(root / "host.sqlite") as db:
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name LIKE 'count_%'"
        ).fetchone()


@pytest.mark.parametrize("native", [False, True])
def test_worker_budget_and_revocation(tmp_path, native):
    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "worker.ozro"
    policy = dict(
        PROJECT["countPolicy"], providers=["worker", "collection"], maxCollectionBytes=0
    )
    pin = bundle(image, [dict(PROJECT, countPolicy=policy)])["pin"]
    admit(
        root, image, pin, ["project"], ["alice"], capabilities=["workspace", "document"]
    )
    command = [
        sys.executable,
        "-m",
        "ozma_sdk.workspace_worker",
        root,
        "--user",
        "alice",
        "--workspace",
        "project",
        "--binding-id",
        "slides",
    ]
    with serve(root, native) as host:
        path = "/plan?app=project&surface=overview&view=readings&since="
        source = call(host, "/plan?app=project&surface=briefing", "alice")
        payload = dict(
            principal="alice",
            revision=source["revision"],
            version=0,
            value=json.dumps({"files": [dict(name="Deck", data={"slides": [{}, {}]})]}),
        )
        state = "/state/" + source["app"]["id"]
        call(host, state, "alice", "PUT", payload)
        before = call(host, path + "initial", "alice")
        assert (
            before["readings"][1]["provider"] == "unavailable"
            and before["readings"][1]["value"] is None
        )
        assert json.loads(subprocess.check_output(command)) == {"version": 1}
        result = call(host, path + before["cursor"], "alice")
        assert (
            result["readings"][1]["provider"] == "worker"
            and result["readings"][1]["value"] == 2
        )
        assert call(host, path + result["cursor"], "alice", expected=204) == b""
        call(
            host, state, "alice", "PUT", dict(payload, version=1, value='{"files":[]}')
        )
        assert (
            call(host, path + result["cursor"], "alice")["readings"][1]["provider"]
            == "unavailable"
        )
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute(
                "DELETE FROM grants WHERE name=? AND app=?",
                ("alice", source["app"]["id"]),
            )
        assert subprocess.run(command, capture_output=True).returncode != 0
        assert len(call(host, path + "initial", "alice")["readings"]) == 1


@pytest.mark.parametrize("native_writer", [False, True])
def test_peer_watch(tmp_path, native_writer):
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "peer.ozro"
    policy = dict(PROJECT["countPolicy"], providers=["worker"], maxCollectionBytes=0)
    pin = bundle(image, [dict(PROJECT, countPolicy=policy)])["pin"]
    admit(
        root,
        image,
        pin,
        ["project"],
        ["alice", "bob"],
        capabilities=["workspace", "document"],
    )
    with (
        serve(root, True) as reader,
        serve(root, native_writer) as writer,
        ThreadPoolExecutor(max_workers=4) as pool,
    ):
        path = "/plan?app=project&surface=overview&view=readings&watch=1&since="

        def subscribe(snapshot):
            # One excess request returns immediately, proving three requests
            # are already waiting before the other process performs its write.
            def request():
                import http.client, base64

                password = json.loads((root / "accounts.json").read_text())["alice"]
                auth = base64.b64encode(("alice:" + password).encode()).decode()
                conn = http.client.HTTPConnection(
                    "127.0.0.1", reader.server_port, timeout=6
                )
                try:
                    conn.request(
                        "GET",
                        path + snapshot["cursor"],
                        headers={"Authorization": "Basic " + auth},
                    )
                    response = conn.getresponse()
                    return response.status, response.read()
                finally:
                    conn.close()

            done, pending = wait(
                [pool.submit(request) for _ in range(4)],
                timeout=3,
                return_when=FIRST_COMPLETED,
            )
            assert len(done) == 1 and done.pop().result() == (204, b"")
            return pending

        def receive(pending):
            replies = [f.result(timeout=3) for f in pending]
            assert len(replies) == 3 and all(s == 200 for s, _ in replies)
            snapshots = [json.loads(body) for _, body in replies]
            assert snapshots[0] == snapshots[1] == snapshots[2]
            return snapshots[0]

        def save(user, surface):
            source = call(writer, "/plan?app=project&surface=" + surface, user)
            payload = dict(
                principal=user,
                revision=source["revision"],
                version=0,
                value=json.dumps(
                    {"files": [dict(name="Deck", data={"slides": [{}, {}]})]}
                ),
            )
            call(writer, "/state/" + source["app"]["id"], user, "PUT", payload)

        pending = subscribe(call(reader, path + "initial", "alice"))
        save("bob", "briefing")
        save("alice", "design")
        assert not wait(pending, timeout=0.8, return_when=FIRST_COMPLETED).done
        save("alice", "briefing")
        changed = receive(pending)
        assert changed["readings"][1]["provider"] == "unavailable"
        pending = subscribe(changed)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "ozma_sdk.workspace_worker",
                root,
                "--user",
                "alice",
                "--workspace",
                "project",
                "--binding-id",
                "slides",
            ],
            check=True,
        )
        published = receive(pending)
        assert published["readings"][1]["value"] == 2
        pending = subscribe(published)
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute(
                "DELETE FROM grants WHERE name='alice' AND app IN (SELECT id FROM apps WHERE resource='surface:project:briefing')"
            )
        assert [r["source"] for r in receive(pending)["readings"]] == ["budget"]


@pytest.mark.parametrize("native", [False, True])
def test_independent_workspace_peer(tmp_path, native):
    from ozma_sdk.workspace_peer import WorkspacePeer
    from concurrent.futures import ThreadPoolExecutor

    local, remote = tmp_path / "consumer", tmp_path / "owner"
    image = tmp_path / "shared.ozro"
    pin = bundle(image, [PROJECT])["pin"]
    for root in [local, remote]:
        init(root, 10)
        admit(
            root,
            image,
            pin,
            ["project"],
            ["alice"],
            capabilities=["workspace", "document"],
        )
    password = json.loads((remote / "accounts.json").read_text())["alice"]
    with serve(remote, native) as host:
        origin = f"http://127.0.0.1:{host.server_port}"

        def client(binding="slides", url=origin, **kwargs):
            return WorkspacePeer(
                local, url, "alice", password, "project", "overview", binding, **kwargs
            )

        for url in (
            "http://other.invalid",
            "https://user@example.org",
            "https://example.org/path",
        ):
            with pytest.raises(ValueError):
                client(url=url)
        with pytest.raises(ValueError):
            client(max_bytes=32).refresh()
        peer = client()
        assert peer.refresh()["value"] == 0 and peer.watch == native
        first = peer.cursor
        assert peer.refresh()["value"] == 0 and peer.cursor == first
        source = call(host, "/plan?app=project&surface=briefing", "alice")
        payload = dict(
            principal="alice",
            revision=source["revision"],
            version=0,
            value=json.dumps(
                {"files": [dict(name="private", data={"slides": [{}, {}]})]}
            ),
        )
        with ThreadPoolExecutor() as pool:
            if native:
                future = pool.submit(peer.refresh, wait=True)
            call(host, "/state/" + source["app"]["id"], "alice", "PUT", payload)
            changed = future.result(timeout=3) if native else peer.refresh()
        assert changed["value"] == 2 and first != peer.cursor
        assert "private" not in json.dumps(changed)
        path = "/plan?app=project&surface=overview&view=readings&binding=slides&since=initial"
        assert len(call(host, path, "alice")["readings"]) == 1
        call(host, path.replace("slides", "unknown"), "alice", expected=403)
        call(host, path + "&binding=budget-total", "alice", expected=400)
        call(host, path.replace("binding=slides", "binding="), "alice", expected=400)
        if native:
            import http.client

            sent = threading.Event()
            original = http.client.HTTPConnection.request

            def signal(conn, *args, **kwargs):
                original(conn, *args, **kwargs)
                sent.set()

            from unittest.mock import patch

            cancelled = client()
            cancelled.refresh()
            with (
                patch.object(http.client.HTTPConnection, "request", signal),
                ThreadPoolExecutor() as pool,
            ):
                pending = pool.submit(cancelled.refresh, wait=True)
                assert sent.wait(2)
                cancelled.close()
                with pytest.raises((OSError, http.client.HTTPException, RuntimeError)):
                    pending.result(timeout=3)
                assert cancelled.reading is None and cancelled.cursor is None
        with sqlite3.connect(local / "host.sqlite") as db:
            assert not db.execute(
                "SELECT 1 FROM state WHERE app=?", (source["app"]["id"],)
            ).fetchone()
        with sqlite3.connect(remote / "host.sqlite") as db:
            db.execute(
                "DELETE FROM grants WHERE name=? AND app=?",
                ("alice", source["app"]["id"]),
            )
        with pytest.raises(PermissionError):
            peer.refresh()
        assert peer.reading is None and peer.cursor is None
        offers = call(host, "/plan?app=project&surface=overview&view=offers", "alice")
        assert [o["source"] for o in offers["offers"]] == ["budget"]
        other = client("budget-total")
        assert other.refresh()["source"] == "budget"
        other.close()
        assert other.reading is None
        with pytest.raises(RuntimeError):
            other.refresh()
        with sqlite3.connect(local / "host.sqlite") as db:
            db.execute("DELETE FROM grants WHERE name='alice' AND app='project'")
        with pytest.raises(PermissionError):
            client()


@pytest.mark.parametrize("native", [False, True])
def test_delegated_peer(tmp_path, native):
    from ozma_sdk.workspace_access import issue, revoke
    from ozma_sdk.workspace_peer import WorkspacePeer

    local, remote = tmp_path / "consumer", tmp_path / "owner"
    image = tmp_path / "shared.ozro"
    pin = bundle(image, [PROJECT])["pin"]
    for root in (local, remote):
        init(root, 10)
        admit(
            root,
            image,
            pin,
            ["project"],
            ["alice"],
            capabilities=["workspace", "document"],
        )
    params = (remote, "alice", "project", "overview", "slides")
    for ttl in (0, True, 86401):
        with pytest.raises(ValueError):
            issue(*params, ttl)
    with pytest.raises(PermissionError):
        issue(remote, "bob", "project", "overview", "slides", 60)
    handle, token = issue(*params, 60)
    with serve(remote, native) as host:
        origin = f"http://127.0.0.1:{host.server_port}"

        def reader(token):
            return WorkspacePeer(
                local,
                origin,
                "alice",
                None,
                "project",
                "overview",
                "slides",
                token=token,
            )

        peer = reader(token)
        assert peer.refresh()["value"] == 0 and peer.refresh()["value"] == 0
        headers = {"Authorization": "Bearer " + token}
        path = "/plan?app=project&surface=overview&binding=slides&view=offers"
        offers = call(host, path, **headers)
        assert [o["id"] for o in offers["offers"]] == ["slides"]
        for denied in [
            "/plan?app=project",
            "/state/" + offers["app"],
            "/changes/" + offers["app"],
            path.replace("overview", "briefing"),
            path.replace("slides", "budget-total"),
            path.replace("&binding=slides", ""),
            path.replace("offers", "other"),
        ]:
            call(host, denied, expected=403, **headers)
        call(
            host,
            "/state/" + offers["app"],
            method="PUT",
            body={},
            expected=403,
            **headers,
        )
        assert revoke(remote, handle)
        with pytest.raises(PermissionError):
            peer.refresh()
        assert peer.reading is None and peer.cursor is None
        handle, token = issue(*params, 60)
        with sqlite3.connect(remote / "host.sqlite") as db:
            db.execute("UPDATE reading_tokens SET expires=0")
        with pytest.raises(PermissionError):
            reader(token).refresh()
        if native:
            handle, short = issue(*params, 2)
            limited = reader(short)
            limited.refresh()
            with pytest.raises(PermissionError):
                limited.refresh(wait=True)
            assert limited.reading is None
        handle, token = issue(*params, 60)
        with sqlite3.connect(remote / "host.sqlite") as db:
            db.execute(
                "DELETE FROM grants WHERE name='alice' AND app IN (SELECT id FROM apps WHERE resource='surface:project:briefing')"
            )
        with pytest.raises(PermissionError):
            reader(token).refresh()
        assert not revoke(remote, handle)


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("native_consumer", [False, True])
def test_routed_workspace(tmp_path, native, native_consumer):
    from ozma_sdk.workspace_access import issue, revoke

    local, remote = tmp_path / "consumer", tmp_path / "owner"
    image = tmp_path / "shared.ozro"
    pin = bundle(image, [PROJECT])["pin"]
    for root in (local, remote):
        init(root, 10)
        admit(
            root,
            image,
            pin,
            ["project"],
            ["alice", "bob"],
            capabilities=["workspace", "document"],
        )
    handle, token = issue(remote, "alice", "project", "overview", "slides", 300)
    secret = tmp_path / "token"
    secret.write_text(token)
    secret.chmod(0o600)
    config = tmp_path / "routes.json"
    # Native startup checks host migrations before validating the routes file.
    with Host(local, 0):
        pass

    def save(host, count, version=0):
        source = call(host, "/plan?app=project&surface=briefing", "alice")
        payload = dict(
            principal="alice",
            revision=source["revision"],
            version=version,
            value=json.dumps(
                {"files": [dict(name="Deck", data={"slides": [{}] * count})]}
            ),
        )
        call(host, "/state/" + source["app"]["id"], "alice", "PUT", payload)

    with serve(remote, native) as owner:
        origin = f"http://127.0.0.1:{owner.server_port}"
        route = dict(
            principal="alice",
            workspace="project",
            surface="overview",
            binding="slides",
            origin=origin,
            tokenFile="token",
            maxBytes=8192,
            pin=pin,
        )

        def configure(routes):
            config.write_text(
                json.dumps(dict(schema="org.ozma.workspace-routes/1", routes=routes))
            )

        for invalid in [
            [route, route],
            [dict(route, pin="old")],
            [dict(route, origin="http://example.org")],
            [dict(route, origin="https://user@example.org")],
            [dict(route, origin=origin + "/path")],
            [dict(route, maxBytes=0)],
        ]:
            configure(invalid)
            with pytest.raises(ValueError):
                Host(local, 0, workspace_routes=config)
            if native_consumer and os.getenv("OZMA_NATIVE_DELIVERY"):
                result = subprocess.run(
                    [
                        os.environ["OZMA_NATIVE_DELIVERY"],
                        local,
                        "0",
                        "--workspace-routes",
                        config,
                    ],
                    capture_output=True,
                    timeout=4,
                )
                assert result.returncode == 2 and token.encode() not in result.stderr
        configure([dict(route, maxBytes=32)])
        with serve(local, native_consumer, workspace_routes=config) as limited:
            assert (
                call(limited, "/plan?app=project", "alice")["readings"][1]["value"]
                is None
            )
        configure([route])
        save(owner, 3)
        with serve(local, native_consumer, workspace_routes=config) as consumer:
            save(consumer, 1)
            path = "/plan?app=project&surface=overview"
            plan = call(consumer, path, "alice")
            assert token not in json.dumps(plan) and origin not in json.dumps(plan)
            assert (
                plan["readings"][1]["value"] == 3
                and plan["readings"][1]["provider"] == "remote"
            )
            assert call(consumer, path, "bob")["readings"][1]["value"] == 0
            compact = path + "&view=readings&since="
            first = call(consumer, compact + "initial", "alice")
            assert (
                call(consumer, compact + first["cursor"], "alice", expected=204) == b""
            )
            save(owner, 4, 1)
            updated = call(consumer, compact + first["cursor"], "alice")
            assert updated["readings"][1]["value"] == 4
            _, local_token = issue(local, "alice", "project", "overview", "slides", 60)
            call(
                consumer,
                path + "&view=readings&binding=slides",
                Authorization="Bearer " + local_token,
                expected=403,
            )
            revoke(remote, handle)
            denied = call(consumer, compact + updated["cursor"], "alice")
            assert denied["readings"][1]["value"] is None
            assert denied["readings"][0]["source"] == "budget"
        with serve(local, native_consumer) as consumer:
            assert call(consumer, path, "alice")["readings"][1]["value"] == 1


@pytest.mark.parametrize("native", [False, True])
def test_independent_routes_on_one_target(tmp_path, native):
    from ozma_sdk.workspace_access import issue, revoke

    local, finance, design = [tmp_path / n for n in ("local", "finance", "design")]
    image = tmp_path / "shared.ozro"
    pin = bundle(image, [PROJECT])["pin"]
    for root in [local, finance, design]:
        init(root, 10)
        admit(
            root,
            image,
            pin,
            ["project"],
            ["alice"],
            capabilities=["workspace", "document"],
        )

    def route(root, host, binding):
        handle, token = issue(root, "alice", "project", "overview", binding, 300)
        secret = tmp_path / (binding + ".token")
        secret.touch(mode=0o600)
        secret.write_text(token)
        return handle, dict(
            principal="alice",
            workspace="project",
            surface="overview",
            binding=binding,
            origin=f"http://127.0.0.1:{host.server_port}",
            tokenFile=secret.name,
            maxBytes=8192,
            pin=pin,
        )

    def write(host, surface, data, version=0):
        source = call(host, "/plan?app=project&surface=" + surface, "alice")
        call(
            host,
            "/state/" + source["app"]["id"],
            "alice",
            "PUT",
            dict(
                principal="alice",
                revision=source["revision"],
                version=version,
                value=json.dumps(
                    {"files": [dict(name="private", slot="primary", data=data)]}
                ),
            ),
        )

    with serve(finance, False) as a, serve(design, True) as b:
        handle, money = route(finance, a, "budget-total")
        _, deck = route(design, b, "slides")
        write(a, "budget", {"cells": [["34"]]})
        write(b, "briefing", {"slides": [{}, {}]})
        config = tmp_path / "routes.json"
        config.write_text(
            json.dumps(dict(schema="org.ozma.workspace-routes/1", routes=[deck, money]))
        )
        with serve(local, native, workspace_routes=config) as consumer:
            path = "/plan?app=project&surface=overview&view=readings&since="

            def read(cursor, expected):
                result = call(consumer, path + cursor, "alice")
                assert [r["value"] for r in result["readings"]] == expected
                assert all(r["provider"] == "remote" for r in result["readings"])
                return result["cursor"]

            cursor = read("initial", ["34", 2])
            assert call(consumer, path + cursor, "alice", expected=204) == b""
            write(a, "budget", {"cells": [["91"]]}, 1)
            cursor = read(cursor, ["91", 2])
            assert revoke(finance, handle)
            cursor = read(cursor, [None, 2])
            write(b, "briefing", {"slides": [{}]}, 1)
            read(cursor, [None, 1])
            with sqlite3.connect(local / "host.sqlite") as db:
                db.execute(
                    "DELETE FROM grants WHERE name='alice' AND app IN (SELECT id FROM apps WHERE resource='surface:project:budget')"
                )
            result = call(consumer, path + "initial", "alice")
            assert [r["id"] for r in result["readings"]] == ["slides"]


@pytest.mark.parametrize("native", [False, True])
def test_cross_package_measure(tmp_path, native):
    from ozma_sdk.delivery import stage_provider
    from ozma_sdk.workspace_access import issue, revoke

    local, remote = tmp_path / "consumer", tmp_path / "owner"
    studio = json.loads(
        (
            Path(__file__).resolve().parents[3] / "examples/delivery/studio.json"
        ).read_text()
    )[0]
    studio["bindings"].append(
        dict(studio["bindings"][0], id="decks-total", measure="document-count")
    )

    def install(root, app):
        init(root, 10)
        image = tmp_path / (app["id"] + ".ozro")
        pin = bundle(image, [app])["pin"]
        admit(
            root,
            image,
            pin,
            [app["id"]],
            ["alice"],
            capabilities=["workspace", "document"],
        )
        with Host(root, 0):
            pass
        return pin

    pin = install(local, PROJECT)
    other = install(remote, studio)
    assert other != pin
    with pytest.raises(ValueError):
        stage_provider(local, remote / (other + ".ozro"), pin, "studio")
    assert not (local / (other + ".ozro")).exists()
    for _ in range(2):
        stage_provider(local, remote / (other + ".ozro"), other, "studio")
    handle, token = issue(remote, "alice", "studio", "review", "published-slides", 120)
    secret = tmp_path / "secret"
    secret.touch(mode=0o600)
    secret.write_text(token)
    config = tmp_path / "routes.json"
    with serve(remote, not native) as owner:
        provider = dict(
            workspace="studio", surface="review", binding="published-slides", pin=other
        )
        route = dict(
            workspace="project",
            surface="overview",
            binding="slides",
            pin=pin,
            provider=provider,
            principal="alice",
            origin=f"http://127.0.0.1:{owner.server_port}",
            tokenFile="secret",
            maxBytes=8192,
        )

        def configure(r):
            config.write_text(
                json.dumps(dict(schema="org.ozma.workspace-routes/1", routes=[r]))
            )

        for invalid in (
            dict(route, binding="budget-total"),
            dict(route, provider=dict(provider, binding="decks-total")),
            dict(route, provider=dict(provider, surface="decks")),
            dict(route, provider=dict(provider, pin=pin)),
        ):
            configure(invalid)
            with pytest.raises((KeyError, ValueError, FileNotFoundError)):
                Host(local, 0, workspace_routes=config)
            if native and os.getenv("OZMA_NATIVE_DELIVERY"):
                assert (
                    subprocess.run(
                        [
                            os.environ["OZMA_NATIVE_DELIVERY"],
                            local,
                            "0",
                            "--workspace-routes",
                            config,
                        ],
                        timeout=4,
                    ).returncode
                    == 2
                )
        configure(route)
        with serve(local, native, workspace_routes=config) as consumer:
            path = "/plan?app=project&surface=overview&view=readings&since="
            before = call(consumer, path + "initial", "alice")
            assert before["readings"][1]["value"] == 0
            source = call(owner, "/plan?app=studio&surface=decks", "alice")
            call(
                owner,
                "/state/" + source["app"]["id"],
                "alice",
                "PUT",
                dict(
                    principal="alice",
                    revision=source["revision"],
                    version=0,
                    value=json.dumps(
                        {"files": [dict(name="private", data={"slides": [{}, {}, {}]})]}
                    ),
                ),
            )
            after = call(consumer, path + before["cursor"], "alice")
            reading = after["readings"][1]
            assert (
                reading["id"],
                reading["source"],
                reading["value"],
                reading["provider"],
            ) == ("slides", "briefing", 3, "remote")
            assert all(
                word not in json.dumps(after)
                for word in ("private", "studio", "published-slides", other, token)
            )
            assert call(consumer, path + after["cursor"], "alice", expected=204) == b""
            revoke(remote, handle)
            assert (
                call(consumer, path + after["cursor"], "alice")["readings"][1]["value"]
                is None
            )
        with sqlite3.connect(local / "host.sqlite") as db:
            assert not db.execute("SELECT 1 FROM apps WHERE id='studio'").fetchone()


@pytest.mark.parametrize("native", [False, True])
def test_package_defined_energy(tmp_path, native):
    examples = Path(__file__).resolve().parents[3] / "examples/delivery"
    app = json.loads((examples / "operations.json").read_text())[0]
    stock = app["bindings"][1]
    energy = dict(
        stock,
        id="energy",
        label="Meter",
        column=5,
        measure=dict(
            stock["measure"],
            quantity="example.meter-total/1",
            unit="kW.h",
            precision=38,
            scale=6,
        ),
    )
    app["bindings"].append(energy)
    root = tmp_path / "host"
    image = tmp_path / "energy.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root,
        image,
        pin,
        ["operations"],
        ["alice"],
        capabilities=["workspace", "document"],
    )
    with serve(root, native) as host:
        source = call(host, "/plan?app=operations&surface=inventory", "alice")
        exact = "9" * 32 + ".000001"
        for version, (count, amount) in enumerate(
            [("125", exact), ("-1", "-" + exact), ("1.0", "1" + exact)]
        ):
            data = {
                "cells": [
                    ["-18.50", count, str(time.time_ns() // 1000000), "good", amount]
                ]
            }
            call(
                host,
                "/state/" + source["app"]["id"],
                "alice",
                "PUT",
                dict(
                    principal="alice",
                    revision=source["revision"],
                    version=version,
                    value=json.dumps(
                        {"files": [dict(name="Log", slot="primary", data=data)]}
                    ),
                ),
            )
            readings = call(host, "/plan?app=operations&surface=overview", "alice")[
                "readings"
            ]
            assert readings[2]["measure"] == energy["measure"]
            assert [r["value"] for r in readings] == [
                "-18.50",
                count if version == 0 else None,
                exact if version == 0 else None,
            ]


def test_decimal_schemas():
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    sdk = Path(__file__).resolve().parents[3]
    schemas = [
        json.loads(
            (sdk / "spec/schemas/display" / (name + "-v1.schema.json")).read_text()
        )
        for name in ("delivery-workspace", "workspace-offers", "delivery-document")
    ]
    registry = Registry().with_resources(
        (s["$id"], Resource.from_contents(s)) for s in schemas
    )
    validator = Draft202012Validator(schemas[0], registry=registry)
    dispatch=json.loads((sdk/'examples/delivery/temperature-dispatch.json').read_text())[0]
    validator.validate(dispatch)
    dispatch['bindings'][-1]['incident']['response']['queue']['dispatch']['maxPerRun']=17
    assert not validator.is_valid(dispatch)
    queued=json.loads((sdk/'examples/delivery/temperature-queue.json').read_text())[0]
    validator.validate(queued)
    queued['bindings'][-1]['incident']['response']['queue']['maxAttempts']=11
    assert not validator.is_valid(queued)
    maintenance = json.loads((sdk/'examples/delivery/temperature-maintenance.json').read_text())[0]
    validator.validate(maintenance)
    maintenance['bindings'][-1]['incident']['response']['provider']='external'
    assert not validator.is_valid(maintenance)
    incidents=json.loads((sdk/'examples/delivery/temperature-incidents.json').read_text())[0]
    validator.validate(incidents)
    incidents['bindings'][-1]['incident']['retention']=65
    assert not validator.is_valid(incidents)
    watch = json.loads(
        (sdk / "examples/delivery/temperature-sustained.json").read_text()
    )[0]
    validator.validate(watch)
    del watch["bindings"][-1]["measure"]["window"]["maxGapMs"]
    assert not validator.is_valid(watch)
    conditions = json.loads(
        (sdk / "examples/delivery/temperature-conditions.json").read_text()
    )[0]
    validator.validate(conditions)
    del conditions["bindings"][-1]["measure"]["range"]
    assert not validator.is_valid(conditions)
    window = json.loads(
        (sdk / "examples/delivery/temperature-window.json").read_text()
    )[0]
    validator.validate(window)
    window["bindings"][1]["measure"]["window"]["minSamples"] = 0
    assert not validator.is_valid(window)
    history = json.loads(
        (sdk / "examples/delivery/temperature-history.json").read_text()
    )[0]
    validator.validate(history)
    del history["bindings"][1]["input"]
    assert not validator.is_valid(history)
    for app in json.loads(
        (sdk / "examples/delivery/published-operations.json").read_text()
    ):
        validator.validate(app)
        app["bindings"][0]["column"] = 1
        assert not validator.is_valid(app)
    for name in ("finance", "funded-project", "operations", "cold-store"):
        app = json.loads((sdk / "examples/delivery" / (name + ".json")).read_text())[0]
        validator.validate(app)
        app["bindings"][0]["measure"]["scale"] = 38
        assert not validator.is_valid(app)


def test_history_contract():
    from ozma_sdk.delivery_intent import compose_workspace

    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/temperature-history.json"
        ).read_text()
    )[0]
    raw, low, *_ = app["bindings"]
    for retention in (1, 257, True, 2.5):
        with pytest.raises(ValueError):
            compose_workspace(
                dict(
                    app,
                    bindings=[
                        dict(raw, measure=dict(raw["measure"], retention=retention))
                    ],
                )
            )
    for change in [
        dict(input="low"),
        dict(input="missing"),
        dict(measure=dict(low["measure"], statistic="sum")),
        dict(measure=dict(low["measure"], unit="K")),
        dict(measure=dict(low["measure"], retention=3)),
    ]:
        with pytest.raises(ValueError):
            compose_workspace(dict(app, bindings=[raw, dict(low, **change)]))


@pytest.mark.parametrize("native", [False, True])
def test_observation_history(tmp_path, native):
    from ozma_sdk.workspace_access import issue, revoke

    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/temperature-history.json"
        ).read_text()
    )[0]
    for binding in app["bindings"]:
        binding["measure"]["precision"] = 38
    image = tmp_path / "history.ozro"
    pin = bundle(image, [app])["pin"]
    root = tmp_path / "host"
    init(root, 10)
    admit(
        root,
        image,
        pin,
        ["temperature-history"],
        ["alice", "bob"],
        capabilities=["workspace", "document"],
    )
    scope = (root, "alice", "temperature-history", "overview")
    with pytest.raises(ValueError):
        issue(*scope, "average", 120, publish=True)
    handle, token = issue(*scope, "air", 120, publish=True)
    _, reader = issue(*scope, "average", 120)
    stamp = time.time_ns() // 1000000 - 3000
    path = "/plan?app=temperature-history&surface=overview&view=readings&since="

    def send(i, value, status=200):
        sample = dict(
            publisher="freezer-3-probe",
            observedAtMs=stamp + i,
            quality="good",
            value=value,
        )
        return call(
            host,
            "/observations",
            method="POST",
            body=sample,
            expected=status,
            Authorization="Bearer " + token,
        )

    def check(expected):
        result = call(host, path + "initial", "alice")
        assert [r["value"] for r in result["readings"]] == expected
        return result["cursor"]

    with serve(root, native) as host:
        for i, v in enumerate(["-1.00", "-1.01", "-1.01"]):
            send(i, v)
            check([v, None, None, None])
        send(3, "-1.00")
        cursor = check(["-1.00", "-1.01", "-1.00", "-1.00"])
        send(3, "20.00", 409)
        assert call(host, path + cursor, "alice", expected=204) == b""
        assert revoke(root, handle)
        _, token = issue(*scope, "air", 120, publish=True)
    with serve(root, not native) as host:
        assert call(host, path + cursor, "alice", expected=204) == b""
        send(4, "-1.04")
        check(["-1.04", "-1.04", "-1.00", "-1.02"])
        result = call(
            host, path + "initial&binding=average", Authorization="Bearer " + reader
        )
        assert [r["value"] for r in result["readings"]] == ["-1.02"]
        assert "-1.04" not in json.dumps(result)
        call(
            host,
            path + "initial&binding=air",
            Authorization="Bearer " + reader,
            expected=403,
        )
        assert all(
            r["value"] is None for r in call(host, path + "initial", "bob")["readings"]
        )
        extreme = "9" * 36 + ".99"
        for i in range(5, 9):
            send(i, extreme)
        check([extreme] * 4)
        for i in range(9, 13):
            send(i, "-" + extreme)
        check(["-" + extreme] * 4)
        with sqlite3.connect(root / "host.sqlite") as db:
            assert db.execute(
                "SELECT count(*),min(version),max(version) FROM observation_history"
            ).fetchone() == (4, 10, 13)


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("elapsed", [False, True])
def test_remote_observation_mean(tmp_path, native, elapsed):
    from ozma_sdk.workspace_access import issue
    from ozma_sdk.delivery import stage_provider

    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/temperature-history.json"
        ).read_text()
    )[0]
    for binding in app["bindings"]:
        binding["measure"]["freshness"]["maxAgeMs"] = 10000 if elapsed else 2000
        if elapsed and "input" in binding:
            binding["measure"]["window"] = dict(durationMs=4000, minSamples=3)
    owner, consumer = tmp_path / "owner", tmp_path / "consumer"

    def install(root, workspace):
        init(root, 10)
        image = tmp_path / (workspace["id"] + ".ozro")
        pin = bundle(image, [workspace])["pin"]
        admit(
            root,
            image,
            pin,
            [workspace["id"]],
            ["alice"],
            capabilities=["workspace", "document"],
        )
        return pin

    other = install(owner, app)
    pin = install(consumer, dict(app, id="site", title="Site"))
    stage_provider(consumer, owner / (other + ".ozro"), other, app["id"])
    _, reader = issue(owner, "alice", app["id"], "overview", "average", 120)
    _, writer = issue(owner, "alice", app["id"], "overview", "air", 120, publish=True)
    secret = tmp_path / "mean.token"
    secret.touch(mode=0o600)
    secret.write_text(reader)
    config = tmp_path / "routes.json"
    with serve(owner, not native) as remote:
        route = dict(
            principal="alice",
            workspace="site",
            surface="overview",
            binding="average",
            pin=pin,
            origin=f"http://127.0.0.1:{remote.server_port}",
            tokenFile=secret.name,
            maxBytes=8192,
            provider=dict(
                workspace=app["id"], surface="overview", binding="average", pin=other
            ),
        )
        config.write_text(
            json.dumps(dict(schema="org.ozma.workspace-routes/1", routes=[route]))
        )
        with serve(consumer, native, workspace_routes=config) as local:

            def send(value, stamp):
                call(
                    remote,
                    "/observations",
                    method="POST",
                    body=dict(
                        publisher="freezer-3-probe",
                        value=value,
                        observedAtMs=stamp,
                        quality="good",
                    ),
                    Authorization="Bearer " + writer,
                )

            stamp = time.time_ns() // 1000000 - 100
            for i, value in enumerate(["-18.00", "-17.00", "-19.00", "-16.00"]):
                send(value, stamp + i - (2600 if elapsed and i == 0 else 0))
            path = "/plan?app=site&surface=overview&view=readings&since="
            result = call(local, path + "initial", "alice")
            assert [r["value"] for r in result["readings"]] == [
                None,
                None,
                None,
                "-17.50",
            ]
            reading = result["readings"][-1]
            assert reading["provider"] == "remote"
            assert call(local, path + result["cursor"], "alice", expected=204) == b""
            time.sleep(
                max(0, (reading["expiresAtMs"] - time.time_ns() // 1000000 + 10) / 1000)
            )
            expired = call(local, path + result["cursor"], "alice")
            if elapsed:
                changed = expired["readings"][-1]
                assert changed["value"] == "-17.33" and changed["sampleCount"] == 3
                assert (
                    changed["version"] == reading["version"]
                    and changed["firstObservedAtMs"] == stamp + 1
                )
                assert changed["expiresAtMs"] == stamp + 4001
                assert (
                    call(local, path + expired["cursor"], "alice", expected=204) == b""
                )
                time.sleep(
                    max(
                        0,
                        (changed["expiresAtMs"] - time.time_ns() // 1000000 + 30)
                        / 1000,
                    )
                )
                expired = call(local, path + expired["cursor"], "alice")
            assert expired["readings"][-1]["value"] is None
            now = time.time_ns() // 1000000
            if elapsed:
                send("-15.00", now - 2)
                send("-19.00", now - 1)
            send("-20.00", now)
            assert (
                call(local, path + expired["cursor"], "alice")["readings"][-1]["value"]
                == "-18.00"
            )
            with sqlite3.connect(consumer / "host.sqlite") as db:
                assert not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='observation_history'"
                ).fetchone()


@pytest.mark.parametrize("native", [False, True])
def test_window_retention_boundary(tmp_path, native):
    from ozma_sdk.delivery_intent import compose_workspace
    from ozma_sdk.workspace_access import issue

    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/temperature-window.json"
        ).read_text()
    )[0]
    for b in app["bindings"]:
        b["measure"]["retention"] = 3
        if "input" in b:
            b["measure"]["window"] = dict(durationMs=5000, minSamples=3)
    window = app["bindings"][-1]["measure"]["window"]
    for bad in [
        dict(minSamples=0),
        dict(minSamples=4),
        dict(durationMs=999),
        dict(durationMs=86400001),
        dict(minSamples=True),
        dict(extra=1),
    ]:
        app["bindings"][-1]["measure"]["window"] = dict(window, **bad)
        with pytest.raises(ValueError):
            compose_workspace(app)
    app["bindings"][-1]["measure"]["window"] = window
    root = tmp_path / "host"
    image = tmp_path / "window.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root, image, pin, [app["id"]], ["alice"], capabilities=["workspace", "document"]
    )
    _, token = issue(root, "alice", app["id"], "overview", "air", 120, publish=True)
    path = "/plan?app=temperature-window&surface=overview&view=readings&since="
    with serve(root, native) as host:
        now = time.time_ns() // 1000000
        for offset, value in [
            (3000, "-25.00"),
            (300, "-17.00"),
            (200, "-19.00"),
            (100, "-18.00"),
        ]:
            call(
                host,
                "/observations",
                method="POST",
                body=dict(
                    publisher="freezer-3-probe",
                    value=value,
                    quality="good",
                    observedAtMs=now - offset,
                ),
                Authorization="Bearer " + token,
            )
        truncated = call(host, path + "initial", "alice")
        assert [r["value"] for r in truncated["readings"]] == [
            "-18.00",
            None,
            None,
            None,
        ]
        assert "retryAtMs" not in json.dumps(truncated)
        if not native:
            time.sleep(max(0, (now + 2020 - time.time_ns() // 1000000) / 1000))
        full = call(host, path + truncated["cursor"] + "&watch=1", "alice")
        assert [r["value"] for r in full["readings"]] == [
            "-18.00",
            "-19.00",
            "-17.00",
            "-18.00",
        ]
        assert full["readings"][-1]["sampleCount"] == 3
        assert full["readings"][-1]["expiresAtMs"] == now + 4700
        with sqlite3.connect(root / "host.sqlite") as db:
            assert db.execute("SELECT stamp FROM observation_boundary").fetchall() == [
                (now - 3000,)
            ]
            assert db.execute(
                "SELECT count(*) FROM observation_history"
            ).fetchone() == (3,)


def test_sampling_gap_boundaries(tmp_path, monkeypatch):
    from ozma_sdk.delivery import connect
    from ozma_sdk.observations import publish, read
    from ozma_sdk.workspace_access import issue

    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/temperature-conditions.json"
        ).read_text()
    )[0]
    root, image = tmp_path / "host", tmp_path / "conditions.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root, image, pin, [app["id"]], ["alice"], capabilities=["workspace", "document"]
    )
    _, token = issue(root, "alice", app["id"], "overview", "air", 60, publish=True)
    start = time.time_ns() // 1_000_000
    monkeypatch.setattr(time, "time_ns", lambda: (start + offset) * 1_000_000)
    db = connect(root)
    try:
        for offset, value in [(0, "-20.00"), (25000, "-16.00"), (30000, "-16.01")]:
            publish(
                db,
                token,
                dict(
                    value=value,
                    publisher="freezer-3-probe",
                    quality="good",
                    observedAtMs=start + offset,
                ),
            )
        for offset, expected in [
            (34999, None),
            (35000, "0"),
            (54999, "0"),
            (55000, None),
        ]:
            result = read(db, "alice", app["id"], pin, app["bindings"][-1])
            assert result["value"] == expected
    finally:
        db.close()


def test_outside_count_contract():
    from ozma_sdk.delivery_intent import compose_workspace

    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/temperature-window.json"
        ).read_text()
    )[0]
    low = app["bindings"][1]
    measure = dict(
        low["measure"],
        statistic="outside-count",
        range={"lower": "-20.00", "upper": "-16.00"},
    )
    compose_workspace(
        dict(
            app, bindings=[app["bindings"][0], dict(low, id="outside", measure=measure)]
        )
    )
    for invalid_range in (
        {"lower": "-16.00", "upper": "-20.00"},
        {"lower": -20, "upper": "-16.00"},
        {"lower": "-20", "upper": "-16.00"},
        {"lower": "-20.00", "upper": "-16.00", "extra": 1},
    ):
        with pytest.raises(ValueError):
            compose_workspace(
                dict(
                    app,
                    bindings=[
                        app["bindings"][0],
                        dict(low, measure=dict(measure, range=invalid_range)),
                    ],
                )
            )
    for invalid in (
        dict(window=dict(measure["window"], maxGapMs=0)),
        dict(window=dict(measure["window"], maxGapMs=True)),
        dict(window=dict(measure["window"], maxGapMs=60001)),
    ):
        with pytest.raises(ValueError):
            compose_workspace(
                dict(
                    app,
                    bindings=[
                        app["bindings"][0],
                        dict(low, measure=dict(measure, **invalid)),
                    ],
                )
            )


@pytest.mark.parametrize("native", [False, True])
def test_publisher_outside_count(tmp_path, native):
    from ozma_sdk.workspace_access import issue

    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/temperature-window.json"
        ).read_text()
    )[0]
    source = app["bindings"][0]
    outside = dict(app["bindings"][1], id="outside-count", label="Outside")
    outside["measure"] = dict(
        outside["measure"],
        statistic="outside-count",
        range={"lower": "-20.00", "upper": "-16.00"},
        window={"durationMs": 10000, "minSamples": 1, "maxGapMs": 5000},
    )
    app["bindings"] = [source, outside]
    root = tmp_path / "host"
    image = tmp_path / "outside.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root, image, pin, [app["id"]], ["alice"], capabilities=["workspace", "document"]
    )
    _, token = issue(root, "alice", app["id"], "overview", "air", 120, publish=True)
    path = "/plan?app=temperature-window&surface=overview&view=readings&since="
    with serve(root, native) as host:
        now = time.time_ns() // 1000000

        def send(age, value):
            call(
                host,
                "/observations",
                method="POST",
                body=dict(
                    publisher="freezer-3-probe",
                    observedAtMs=now - age,
                    quality="good",
                    value=value,
                ),
                Authorization="Bearer " + token,
            )

        send(8000, "-20.00")
        assert call(host, path + "initial", "alice")["readings"][1]["value"] is None
        send(4000, "-16.00")
        send(2000, "-19.00")
        assert call(host, path + "initial", "alice")["readings"][1]["value"] == "0"
        send(1000, "-20.01")
        send(100, "-15.99")
        result = call(host, path + "initial", "alice")
        reading = result["readings"][1]
        assert reading["value"] == "2"
        assert reading["type"] == "quantity"
        assert (
            reading["measure"]["unit"] == "Cel" and reading["measure"]["precision"] == 5
        )
        assert reading["sampleCount"] == 5
        assert reading["expiresAtMs"] == now + 2000


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("sustained", [False, True])
def test_remote_condition_count(tmp_path, native, sustained):
    from ozma_sdk.workspace_access import issue
    from ozma_sdk.delivery import stage_provider

    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/temperature-conditions.json"
        ).read_text()
    )[0]
    if sustained:
        app["bindings"][-1]["measure"]["statistic"] = "sustained-outside"
    for b in app["bindings"][1:]:
        b["measure"]["window"] = dict(durationMs=12000, minSamples=3, maxGapMs=5000)

    def install(name):
        root = tmp_path / name
        init(root, 10)
        image = tmp_path / (name + ".ozro")
        pin = bundle(image, [dict(app, id=name)])["pin"]
        admit(
            root, image, pin, [name], ["alice"], capabilities=["workspace", "document"]
        )
        return root, pin

    owner, other = install("probe")
    consumer, pin = install("site")
    stage_provider(consumer, owner / (other + ".ozro"), other, "probe")
    _, reader = issue(owner, "alice", "probe", "overview", "exceptions", 120)
    _, writer = issue(owner, "alice", "probe", "overview", "air", 120, publish=True)
    secret = tmp_path / "count.token"
    secret.touch(mode=0o600)
    secret.write_text(reader)
    with serve(owner, not native) as remote:
        route = dict(
            principal="alice",
            workspace="site",
            surface="overview",
            binding="exceptions",
            pin=pin,
            origin=f"http://127.0.0.1:{remote.server_port}",
            tokenFile=secret.name,
            maxBytes=8192,
            provider=dict(
                workspace="probe", surface="overview", binding="exceptions", pin=other
            ),
        )
        config = tmp_path / "routes.json"
        config.write_text(
            json.dumps(dict(schema="org.ozma.workspace-routes/1", routes=[route]))
        )
        with serve(consumer, native, workspace_routes=config) as local:
            now = time.time_ns() // 1000000

            def send(age, value):
                call(
                    remote,
                    "/observations",
                    method="POST",
                    body=dict(
                        publisher="freezer-3-probe",
                        value=value,
                        quality="good",
                        observedAtMs=now - age,
                    ),
                    Authorization="Bearer " + writer,
                )

            for age, value in [
                (10000, "-20.01"),
                (6000, "-16.00"),
                (2000, "-20.00"),
                (100, "-18.00"),
            ]:
                send(age, "-15.00" if sustained and age < 10000 else value)
            path = "/plan?app=site&surface=overview&view=readings&binding=exceptions&since="
            result = call(local, path + "initial", "alice")
            (only,) = result["readings"]
            assert (
                (only["value"] is False if sustained else only["value"] == "1")
                and only["provider"] == "remote"
                and only["expiresAtMs"] == now + 2000
            )
            assert call(local, path + result["cursor"], "alice", expected=204) == b""
            time.sleep(max(0, (now + 2050 - time.time_ns() // 1000000) / 1000))
            changed = call(local, path + result["cursor"], "alice")["readings"][0]
            assert (
                changed["value"] is True if sustained else changed["value"] == "0"
            ) and changed["expiresAtMs"] == now + 4900
            assert changed["version"] == only["version"]
            if sustained:
                send(0, "-16.00")
                assert (
                    call(local, path + "initial", "alice")["readings"][0]["value"]
                    is False
                )


@pytest.mark.parametrize("native", [False, True])
def test_gap_recovery_without_publication(tmp_path, native):
    from ozma_sdk.workspace_access import issue

    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/temperature-conditions.json"
        ).read_text()
    )[0]
    for b in app["bindings"][1:]:
        b["measure"]["window"] = dict(durationMs=10000, minSamples=3, maxGapMs=5000)
    root = tmp_path / "host"
    image = tmp_path / "conditions.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root, image, pin, [app["id"]], ["alice"], capabilities=["workspace", "document"]
    )
    _, token = issue(root, "alice", app["id"], "overview", "air", 120, publish=True)
    path = (
        "/plan?app=temperature-conditions&surface=overview&view=readings&watch=1&since="
    )
    with serve(root, native) as host:
        now = time.time_ns() // 1000000
        for age in [9500, 3200, 1600, 100]:
            call(
                host,
                "/observations",
                method="POST",
                body=dict(
                    publisher="freezer-3-probe",
                    value="-18.00",
                    quality="good",
                    observedAtMs=now - age,
                ),
                Authorization="Bearer " + token,
            )
        first = call(host, path + "initial", "alice")
        assert [r["value"] for r in first["readings"]] == ["-18.00", None, None]
        if not native:
            time.sleep(max(0, (now + 1830 - time.time_ns() // 1000000) / 1000))
        full = call(host, path + first["cursor"], "alice")
        assert [r["value"] for r in full["readings"]] == ["-18.00", "-18.00", "0"]
        assert full["readings"][-1]["expiresAtMs"] == now + 4900
        if not native:
            time.sleep(max(0, (now + 4930 - time.time_ns() // 1000000) / 1000))
        stale = call(host, path + full["cursor"], "alice")
        assert [r["value"] for r in stale["readings"]] == ["-18.00", None, None]


def test_publisher_watch_and_expiry(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from ozma_sdk.workspace_access import issue

    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/published-operations.json"
        ).read_text()
    )[0]
    app["bindings"][0]["measure"]["freshness"]["maxAgeMs"] = 1500
    root = tmp_path / "host"
    image = tmp_path / "operations.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root,
        image,
        pin,
        ["operations"],
        ["alice"],
        capabilities=["workspace", "document"],
    )
    _, token = issue(
        root, "alice", "operations", "overview", "temperature", 120, publish=True
    )
    path = "/plan?app=operations&surface=overview&view=readings&binding=temperature&watch=1&since="
    with serve(root, True) as host, ThreadPoolExecutor(1) as pool:
        initial = call(host, path + "initial", "alice")
        pending = pool.submit(call, host, path + initial["cursor"], "alice")
        time.sleep(0.2)
        assert not pending.done()
        sample = dict(
            value="-18.50",
            publisher="freezer-3-probe",
            quality="good",
            observedAtMs=time.time_ns() // 1000000,
        )
        call(
            host,
            "/observations",
            method="POST",
            body=sample,
            Authorization="Bearer " + token,
        )
        result = pending.result(timeout=1.4)
        assert result["readings"][0]["value"] == "-18.50"
        expired = call(host, path + result["cursor"], "alice")
        assert (
            expired["readings"][0]["value"] is None
            and expired["cursor"] != result["cursor"]
        )


@pytest.mark.parametrize("native", [False, True])
def test_observation_publisher(tmp_path, native):
    from ozma_sdk.workspace_access import issue, revoke
    from ozma_sdk.delivery_intent import compose_workspace

    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/published-operations.json"
        ).read_text()
    )[0]
    b = app["bindings"][0]
    for bad in [
        dict(column=1),
        dict(measure=dict(b["measure"], retention="forever")),
        dict(measure=dict(b["measure"], freshness="current")),
    ]:
        with pytest.raises(ValueError):
            compose_workspace(dict(app, bindings=[dict(b, **bad)]))
    root = tmp_path / "host"
    image = tmp_path / "operations.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root,
        image,
        pin,
        ["operations"],
        ["alice", "bob"],
        capabilities=["workspace", "document"],
    )
    scope = (root, "alice", "operations", "overview", "temperature", 120)
    path = (
        "/plan?app=operations&surface=overview&view=readings&binding=temperature&since="
    )
    with serve(root, native) as host:
        empty = call(host, path + "initial", "alice")
        assert empty["readings"][0]["value"] is None
        with pytest.raises(ValueError):
            issue(*scope[:4], "stock", 120, publish=True)
        handle, token = issue(*scope, publish=True)
        with pytest.raises(ValueError):
            issue(*scope, publish=True)
        _, reader = issue(*scope)

        def post(sample, expected=200, key=token):
            return call(
                host,
                "/observations",
                method="POST",
                body=sample,
                expected=expected,
                Authorization="Bearer " + key,
            )

        stamp = time.time_ns() // 1000000 - 1000
        sample = dict(
            value="-18.50",
            publisher="freezer-3-probe",
            quality="good",
            observedAtMs=stamp,
        )
        post(sample, 403, reader)
        call(host, path + "initial", Authorization="Bearer " + token, expected=403)
        for change in [
            dict(publisher="other"),
            dict(value="1e2"),
            dict(value=12),
            dict(observedAtMs=stamp + 60000),
            dict(observedAtMs=stamp - 60000),
            dict(quality="bad"),
            dict(binding="stock"),
        ]:
            post(dict(sample, **change), 400)
        post(dict(sample, value="9" * 1100), 413)
        assert post(sample) == {"version": 1}
        post(sample, 409)
        post(dict(sample, observedAtMs=stamp - 1), 409)
        first = call(host, path + empty["cursor"], "alice")
        assert (
            first["readings"][0]["value"] == "-18.50"
            and first["readings"][0]["provider"] == "publisher"
        )
        assert call(host, path + first["cursor"], "alice", expected=204) == b""
        assert call(host, path + "initial", "bob")["readings"][0]["value"] is None
        assert revoke(root, handle)
        post(sample, 403)
        _, next_token = issue(*scope, publish=True)
        post(sample, 409, next_token)
        assert post(
            dict(sample, observedAtMs=stamp + 1, value="-17.25"), 200, next_token
        ) == {"version": 2}
        with sqlite3.connect(root / "host.sqlite") as db:
            assert db.execute("SELECT version,value FROM observations").fetchall() == [
                (2, "-17.25")
            ]
            assert not db.execute("SELECT 1 FROM state").fetchone()
    with serve(root, not native) as host:
        second = call(host, path + first["cursor"], "alice")
        assert second["readings"][0]["value"] == "-17.25"
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute(
                "DELETE FROM grants WHERE name='alice' AND app IN (SELECT source_app FROM observations)"
            )
        post(dict(sample, observedAtMs=stamp + 2), 403, next_token)
        call(host, path + "initial", "alice", expected=403)


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("quantity", [False, True], ids=["budget", "quantity"])
def test_cross_package_decimal(tmp_path, native, quantity):
    from ozma_sdk.delivery import stage_provider
    from ozma_sdk.delivery_intent import compose_workspace
    from ozma_sdk.workspace_access import issue, revoke

    examples = Path(__file__).resolve().parents[3] / "examples/delivery"
    names = ("operations", "cold-store") if quantity else ("funded-project", "finance")
    project, finance = [
        json.loads((examples / (x + ".json")).read_text())[0] for x in names
    ]
    local, remote = tmp_path / "local", tmp_path / "remote"
    b = finance["bindings"][0]
    if quantity:
        finance.update(refreshMs=10000, watchReadings="prefer-owner")
        for binding in [project["bindings"][0], b]:
            binding["measure"]["freshness"]["maxAgeMs"] = 2000
        for bad in [
            dict(timestampColumn=2),
            dict(qualityColumn=3),
            dict(timestampColumn=0),
        ]:
            with pytest.raises(ValueError):
                compose_workspace(dict(finance, bindings=[dict(b, **bad)]))
    invalid = (
        [
            dict(quantity="unversioned"),
            dict(precision=2),
            dict(precision=39),
            dict(signed=1),
            dict(scale=False),
            dict(unit=""),
            dict(provenance="sensor"),
            dict(freshness=dict(maxAgeMs=999, quality="good")),
            dict(freshness=dict(maxAgeMs=2000, quality="bad")),
            dict(freshness="stale"),
        ]
        if quantity
        else [
            dict(currency="aud"),
            dict(scale=True),
            dict(scale=5),
            dict(period="2026-Q5"),
            dict(scope=""),
            dict(freshness="stale"),
        ]
    )
    for change in invalid:
        with pytest.raises(ValueError):
            compose_workspace(
                dict(finance, bindings=[dict(b, measure=dict(b["measure"], **change))])
            )
    mismatches = (
        [
            ("quantity", "example.air-temperature/2"),
            ("unit", "K"),
            ("scope", "other"),
            ("precision", 6),
            ("signed", False),
            ("freshness", dict(maxAgeMs=3000, quality="good")),
            ("scale", 3),
        ]
        if quantity
        else [
            ("currency", "USD"),
            ("period", "2027-Q1"),
            ("scope", "other"),
            ("scale", 3),
        ]
    )
    for key, value in mismatches:
        finance["bindings"].append(
            dict(b, id=key, measure=dict(b["measure"], **{key: value}))
        )

    def install(root, app):
        init(root, 10)
        image = tmp_path / (app["id"] + ".ozro")
        pin = bundle(image, [app])["pin"]
        admit(
            root,
            image,
            pin,
            [app["id"]],
            ["alice"],
            capabilities=["workspace", "document"],
        )
        with Host(root, 0):
            pass
        return pin

    pin = install(local, project)
    other = install(remote, finance)
    stage_provider(local, remote / (other + ".ozro"), other, finance["id"])
    handle, token = issue(remote, "alice", finance["id"], "report", b["id"], 120)
    secret = tmp_path / "secret"
    secret.touch(mode=0o600)
    secret.write_text(token)
    config = tmp_path / "routes.json"
    with serve(remote, not native) as owner:

        def configure(binding):
            provider = dict(
                workspace=finance["id"], surface="report", binding=binding, pin=other
            )
            route = dict(
                principal="alice",
                workspace=project["id"],
                surface="overview",
                binding=project["bindings"][0]["id"],
                pin=pin,
                provider=provider,
                origin=f"http://127.0.0.1:{owner.server_port}",
                tokenFile="secret",
                maxBytes=8192,
            )
            config.write_text(
                json.dumps(dict(schema="org.ozma.workspace-routes/1", routes=[route]))
            )

        for mismatch in finance["bindings"][1:]:
            configure(mismatch["id"])
            with pytest.raises(ValueError, match="incompatible remote measure"):
                Host(local, 0, workspace_routes=config)
            if native and os.getenv("OZMA_NATIVE_DELIVERY"):
                assert (
                    subprocess.run(
                        [
                            os.environ["OZMA_NATIVE_DELIVERY"],
                            local,
                            "0",
                            "--workspace-routes",
                            config,
                        ],
                        timeout=4,
                    ).returncode
                    == 2
                )
        configure(b["id"])
        from jsonschema import Draft202012Validator

        offers = call(
            owner, f"/plan?app={finance['id']}&surface=report&view=offers", "alice"
        )
        schema = (
            examples.parents[1] / "spec/schemas/display/workspace-offers-v1.schema.json"
        )
        Draft202012Validator(json.loads(schema.read_text())).validate(offers)
        if quantity:
            assert offers["watch"] is False
        source = call(
            owner, f"/plan?app={finance['id']}&surface={b['source']}", "alice"
        )
        with serve(local, native, workspace_routes=config) as consumer:
            path = f"/plan?app={project['id']}&surface=overview&view=readings&binding={project['bindings'][0]['id']}&since="
            initial = call(consumer, path + "initial", "alice")
            assert initial["readings"][0]["value"] is None
            cursor = initial["cursor"]
            values = (
                [
                    "-999.99",
                    "1000.00",
                    "-0.00",
                    "01.20",
                    "+1.00",
                    "1.234",
                    "1e3",
                    "0.00",
                    "-0.01",
                ]
                if quantity
                else [
                    "9007199254740993.01",
                    "1.2",
                    "1.234",
                    "01.20",
                    "-2.00",
                    "=1+2",
                    "1e3",
                    "0.00",
                ]
            )

            def update(version, value, stamp, quality):
                data = {"cells": [["private"], ["", value, str(stamp), quality]]}
                call(
                    owner,
                    "/state/" + source["app"]["id"],
                    "alice",
                    "PUT",
                    dict(
                        principal="alice",
                        revision=source["revision"],
                        version=version,
                        value=json.dumps(
                            {"files": [dict(name="Ledger", slot="primary", data=data)]}
                        ),
                    ),
                )

            for version, value in enumerate(values):
                update(version, value, time.time_ns() // 1000000, "good")
                result = call(consumer, path + cursor, "alice")
                cursor = result["cursor"]
                (reading,) = result["readings"]
                assert reading["value"] == (value if version in (0, 7, 8) else None)
                assert (
                    reading["measure"] == b["measure"]
                    and reading["type"] == b["type"]
                    and reading["provider"] == "remote"
                )
                assert "private" not in json.dumps(result)
            assert call(consumer, path + cursor, "alice", expected=204) == b""
            if quantity:
                assert (
                    reading["quality"] == "good"
                    and reading["expiresAtMs"] == reading["observedAtMs"] + 2000
                )
                time.sleep(
                    max(
                        0,
                        (reading["expiresAtMs"] - time.time_ns() // 1000000 + 10)
                        / 1000,
                    )
                )
                expired = call(consumer, path + cursor, "alice")
                assert (
                    expired["readings"][0]["value"] is None
                    and expired["cursor"] != cursor
                )
                cursor = expired["cursor"]
                assert call(consumer, path + cursor, "alice", expected=204) == b""
                for index, (offset, quality) in enumerate(
                    [(60000, "good"), (-60000, "good"), (0, "bad"), (0, "good")],
                    len(values),
                ):
                    update(index, "-12.50", time.time_ns() // 1000000 + offset, quality)
                    result = call(consumer, path + cursor, "alice")
                    cursor = result["cursor"]
                    assert result["readings"][0]["value"] == (
                        "-12.50" if offset == 0 and quality == "good" else None
                    )
            assert revoke(remote, handle)
            assert (
                call(consumer, path + cursor, "alice")["readings"][0]["value"] is None
            )


def test_owner_watch_capacity_and_revocation(tmp_path):
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
    import base64
    import http.client

    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "watch.ozro"
    pin = bundle(image, [PROJECT])["pin"]
    admit(
        root, image, pin, ["project"], ["alice"], capabilities=["workspace", "document"]
    )
    with serve(root, True) as host:
        path = "/plan?app=project&surface=overview&view=readings&watch=1&since="
        before = call(host, path + "initial", "alice")
        source = call(host, "/plan?app=project&surface=budget", "alice")
        auth = base64.b64encode(
            (
                "alice:" + json.loads((root / "accounts.json").read_text())["alice"]
            ).encode()
        ).decode()

        def watch():
            conn = http.client.HTTPConnection("127.0.0.1", host.server_port, timeout=14)
            try:
                conn.request(
                    "GET",
                    path + before["cursor"],
                    headers={"Authorization": "Basic " + auth},
                )
                response = conn.getresponse()
                return (
                    response.status,
                    response.getheader("X-Ozma-Watch"),
                    response.read(),
                )
            finally:
                conn.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            requests = [pool.submit(watch) for _ in range(4)]
            done, pending = wait(requests, timeout=3, return_when=FIRST_COMPLETED)
            assert len(done) == 1 and done.pop().result() == (204, None, b"")
            # Withdraw another source during the wait. The wake must re-resolve both grants.
            with sqlite3.connect(root / "host.sqlite") as db:
                db.execute(
                    "DELETE FROM grants WHERE name='alice' AND app IN (SELECT id FROM apps WHERE resource='surface:project:briefing')"
                )
            payload = dict(
                principal="alice",
                revision=source["revision"],
                version=0,
                value='{"files":[]}',
            )
            call(host, "/state/" + source["app"]["id"], "alice", "PUT", payload)
            for future in pending:
                status, header, body = future.result(timeout=3)
                assert (status, header) == (200, "resume")
                assert [r["source"] for r in json.loads(body)["readings"]] == ["budget"]


def test_reading_cursor_survives_host_switch(tmp_path):
    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "work.ozro"
    pin = bundle(image, [PROJECT])["pin"]
    admit(
        root, image, pin, ["project"], ["alice"], capabilities=["workspace", "document"]
    )
    path = "/plan?app=project&surface=overview&view=readings&since="

    def save(host, surface, version):
        plan = call(host, "/plan?app=project&surface=" + surface, "alice")
        payload = dict(
            principal="alice",
            revision=plan["revision"],
            version=version,
            value='{"files":[]}',
        )
        call(host, "/state/" + plan["app"]["id"], "alice", "PUT", payload)

    with serve(root, False) as host:
        save(host, "budget", 0)
        cursor = call(host, path + "initial", "alice")["cursor"]
    with serve(root, True) as host:
        save(host, "design", 0)
        assert call(host, path + cursor, "alice", expected=204) == b""
        save(host, "budget", 1)
        changed = call(host, path + cursor, "alice")
        assert changed["readings"][0]["version"] == 2
    with serve(root, False) as host:
        assert call(host, path + changed["cursor"], "alice", expected=204) == b""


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
        changes = path + "&surface=overview&view=readings&since="
        initial = call(host, changes + "initial", "alice")
        cursor = initial.pop("cursor")
        assert initial == compact and len(cursor) == 64
        assert call(host, changes + cursor, "alice", expected=204) == b""
        assert call(host, changes + cursor, "bob")["cursor"] != cursor
        assert (
            call(host, changes.replace("overview", "briefing") + cursor, "alice")[
                "cursor"
            ]
            != cursor
        )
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
        changed = call(host, changes + cursor, "alice")
        assert changed["cursor"] != cursor and changed["readings"][0]["version"] == 1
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
        current = call(host, changes + cursor, "alice")
        assert current["readings"][0]["value"] == "0"
        assert call(host, changes + current["cursor"], "alice", expected=204) == b""
        subprocess.run(revoke + ["--surface", "budget"], check=True)
        remaining = [overview["readings"][1]]
        assert call(host, changes + current["cursor"], "alice")["readings"] == remaining
        assert (
            call(host, path + "&surface=overview&view=readings", "alice")["readings"]
            == remaining
        )
        call(host, path + "&surface=budget", "alice", expected=403)
        call(host, state, "alice", "PUT", dict(payload, version=1), 403)
        call(host, state, "alice", expected=403)
        for surface in ("overview", "briefing"):
            plan = call(host, path + "&surface=" + surface, "alice")
            assert [r["source"] for r in plan["readings"]] == (
                ["briefing"] if surface == "overview" else ["design"]
            )
            assert "Budget" not in json.dumps(plan)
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
def serve(root, native, **options):
    with Host(root, 0, **({} if native else options)) as h:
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
    extra = (
        ["--workspace-routes", options["workspace_routes"]]
        if "workspace_routes" in options
        else []
    )
    with subprocess.Popen([binary, root, "0", *extra], stdout=subprocess.PIPE) as proc:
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
