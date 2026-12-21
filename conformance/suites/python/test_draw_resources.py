import json
from pathlib import Path

from test_delivery import host as host, call
from ozma_sdk.delivery import admit, bundle, connect
from ozma_sdk.ocelot_data import Graph, Seed


def test_draw_resources(host, tmp_path):
    apps = json.loads(
        (Path(__file__).parents[3] / "examples/delivery/draw.json").read_text()
    )
    image = tmp_path / "draw"
    info = bundle(image, apps)
    admit(
        host.root, image, info["pin"], ["draw"], ["alice", "bob"], capabilities=["draw"]
    )
    plan = call(host, "/plan?app=draw", "alice")
    revision = plan["revision"]

    def invoke(operation, args, user="alice", expected=200):
        return call(
            host,
            "/invoke/draw",
            user,
            "POST",
            {
                "operation": operation,
                "args": args,
                "principal": user,
                "revision": revision,
            },
            expected=expected,
        )

    catalog = invoke("catalog", {})
    catalog_nodes = catalog["doc"]["nodes"]
    assert "app-notes" in {node["id"] for node in catalog_nodes}
    assert "app-draw" in {node["id"] for node in catalog_nodes}
    assert "app-notes" in {node["id"] for node in catalog_nodes}
    assert "app-draw" in {node["id"] for node in catalog_nodes}
    with connect(host.root) as db:
        db.execute("DELETE FROM grants WHERE name='bob' AND app='notes'")
    bob_plan = call(host, "/plan?app=draw", "bob")
    bob_revision = bob_plan["revision"]
    bob_catalog = call(
        host,
        "/invoke/draw",
        "bob",
        "POST",
        {
            "operation": "catalog",
            "args": {},
            "principal": "bob",
            "revision": bob_revision,
        },
    )
    bob_nodes = bob_catalog["doc"]["nodes"]
    bob_ids = {node["id"] for node in bob_nodes}
    assert "app-draw" in bob_ids
    assert "app-notes" not in bob_ids
    assert all(node["id"] != "app-notes" for node in bob_nodes)

    doc = {
        "profile": "network",
        "nodes": [
            {
                "id": "a",
                "x": 0,
                "y": 0,
                "w": 10,
                "h": 10,
                "label": "A",
                "type": "rect",
                "fill": "#ff0000",
                "semantic": {
                    "type": "Concept",
                    "properties": {},
                    "resource": "test",
                    "revision": "r1",
                },
            },
            {
                "id": "b",
                "x": 20,
                "y": 0,
                "w": 10,
                "h": 10,
                "label": "B",
                "type": "rect",
                "fill": "#0000ff",
                "semantic": {
                    "type": "Concept",
                    "properties": {},
                    "resource": "test",
                    "revision": "r1",
                },
            },
        ],
        "edges": [
            {
                "id": "e",
                "from": "a",
                "to": "b",
                "label": "links",
                "semantic": {
                    "type": "related",
                    "properties": {},
                    "resource": "test",
                    "revision": "r1",
                },
            }
        ],
        "ink": [],
    }
    saved = invoke("publish", {"key": "test", "doc": doc, "etag": None})
    assert saved["doc"] == doc and saved["revision"] and saved["etag"]
    assert invoke("object", {"key": "test"})["doc"] == doc
    call(
        host,
        "/invoke/draw",
        "bob",
        "POST",
        {
            "operation": "object",
            "args": {"key": "test"},
            "principal": "bob",
            "revision": bob_revision,
        },
        expected=404,
    )
    invoke(
        "publish",
        {"key": "test", "doc": doc, "etag": '"' + "0" * 64 + '"'},
        expected=412,
    )
    invoke("object", {"key": "*"}, expected=400)
    invoke("ozagia", {}, expected=403)

    graph = Graph.create()
    seed = Seed.create("test")
    assert invoke("graph", {"value": graph.data})["revision"] == graph.revision
    assert invoke("seed", {"value": seed.data})["revision"] == seed.revision


def test_draw_queue_projection(host, tmp_path):
    apps = json.loads(
        (Path(__file__).parents[3] / "examples/delivery/draw.json").read_text()
    )
    image = tmp_path / "draw"
    info = bundle(image, apps)
    admit(
        host.root, image, info["pin"], ["draw"], ["alice", "bob"], capabilities=["draw"]
    )
    call(host, "/state/notes", "alice", "PUT", {"version": 0, "value": "alice-secret"})
    call(host, "/state/notes", "bob", "PUT", {"version": 0, "value": "bob-secret"})
    plan = call(host, "/plan?app=draw", "alice")
    result = call(
        host,
        "/invoke/draw",
        "alice",
        "POST",
        {
            "operation": "queue",
            "args": {},
            "principal": "alice",
            "revision": plan["revision"],
        },
    )
    nodes = result["doc"]["nodes"]
    events = [
        n["semantic"]["properties"]
        for n in nodes
        if n.get("semantic", {}).get("type") == "delivery.state"
    ]
    assert len(events) == 1
    assert events[0].get("point") and len(events[0]["point"]) == 64
    assert events[0].get("version") == 1
    assert "alice-secret" not in json.dumps(events[0])
    assert "bob-secret" not in json.dumps(events[0])
