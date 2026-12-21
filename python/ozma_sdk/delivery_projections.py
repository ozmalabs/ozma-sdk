# SPDX-License-Identifier: MIT
"""Safe, read-limited projections for the delivery host's draw app."""

import hashlib
import json
import re
from pathlib import Path

from . import delivery_ozagia
from .ozmads_objects import Objects, ObjectError

MAX = 1024 * 1024


class ProjectionError(Exception):
    def __init__(self, status, message="projection request failed"):
        self.status = status
        super().__init__(message)


def _fail(status=400):
    raise ProjectionError(status)


def _json(value):
    raw = json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    if len(raw) > MAX:
        _fail(413)
    return raw


def _auth(server, db, user, app=None, capability="draw"):
    row = db.execute(
        "SELECT 1 FROM grants WHERE name=? AND app=? AND capability=?",
        (user, app, capability),
    ).fetchone()
    if not row:
        _fail(403)


def _revision(doc):
    return hashlib.sha256(
        json.dumps(
            doc,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
    ).hexdigest()


def _document(nodes, edges=(), profile="architecture"):
    return {"profile": profile, "nodes": nodes, "edges": list(edges), "ink": []}


def invoke(server, db, user, operation, args):
    if not isinstance(args, dict) or not isinstance(user, str):
        _fail()
    root = Path(server.root)
    if operation == "queue" and args == {}:
        rows = db.execute(
            "SELECT q.id,q.status,q.body FROM ozmaqueue q JOIN delta_ledger l ON l.point=q.id WHERE q.channel='delivery.state' AND q.body IS NOT NULL AND length(q.body)<=4096 ORDER BY q.seq DESC LIMIT 500"
        ).fetchall()
        nodes, edges = [], []
        for point, status, body in rows:
            try:
                event = json.loads(body)
                owner, app = json.loads(event["scope"])
                if (
                    owner != user
                    or not db.execute(
                        "SELECT 1 FROM grants WHERE name=? AND app=? AND capability IS NOT NULL",
                        (user, app),
                    ).fetchone()
                ):
                    continue
                version = event.get("version")
                node_id = "event-" + str(point)
                nodes.append(
                    {
                        "id": node_id,
                        "type": "rect",
                        "x": 240,
                        "y": len(nodes) * 90,
                        "w": 180,
                        "h": 75,
                        "label": f"{app} {version or ''} {status}",
                        "fill": "#dceeff",
                        "semantic": {
                            "type": "delivery.state",
                            "resource": app,
                            "revision": str(point),
                            "properties": {
                                "status": status,
                                "point": point,
                                "version": version,
                            },
                        },
                    }
                )
                edges.append(
                    {
                        "id": "edge-" + str(point),
                        "from": "delivery-state",
                        "to": node_id,
                    }
                )
                if len(nodes) == 50:
                    break
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
        nodes.insert(
            0,
            {
                "id": "delivery-state",
                "type": "rect",
                "x": 0,
                "y": 0,
                "w": 180,
                "h": 75,
                "label": "delivery.state",
                "fill": "#dceeff",
                "semantic": {
                    "type": "channel",
                    "resource": "delivery.state",
                    "revision": "",
                    "properties": {},
                },
            },
        )
        return {
            "doc": _document(nodes, edges, "queue"),
            "source": "queue",
            "revision": _revision(nodes),
        }
    if operation == "ozagia" and args == {}:
        if not db.execute(
            "SELECT 1 FROM grants WHERE name=? AND app=? AND capability=?",
            (user, "ozagia", "ozagia"),
        ).fetchone():
            _fail(403)
        binding = (getattr(server, "ozagia", {}) or {}).get(user)
        if not binding:
            _fail(503)
        try:
            result = delivery_ozagia.invoke(binding, "runs", {})
            if result.get("status") != 200:
                _fail(502)
            body = result["body"]
            project = body.get("project", {})
            name = (
                project.get("name", "ozagia") if isinstance(project, dict) else "ozagia"
            )
            nodes = [
                {
                    "id": "project",
                    "type": "rect",
                    "x": 0,
                    "y": 0,
                    "w": 180,
                    "h": 75,
                    "label": name,
                    "fill": "#dceeff",
                    "semantic": {
                        "type": "project",
                        "resource": name,
                        "revision": "",
                        "properties": {},
                    },
                }
            ]
            edges = []
            runs = body.get("runs", [])
            if isinstance(runs, list):
                for i, run in enumerate(runs[:50]):
                    if not isinstance(run, dict):
                        continue
                    rid = (
                        "run-"
                        + hashlib.sha256(
                            str(run.get("session", "")).encode()
                        ).hexdigest()
                    )
                    nodes.append(
                        {
                            "id": rid,
                            "type": "rect",
                            "x": 220,
                            "y": i * 90,
                            "w": 180,
                            "h": 75,
                            "label": str(run.get("state", "run")),
                            "fill": "#dceeff",
                            "semantic": {
                                "type": "run",
                                "resource": str(run.get("session", "")),
                                "revision": str(run.get("revision", "")),
                                "properties": {
                                    "state": run.get("state"),
                                    "session": run.get("session"),
                                },
                            },
                        }
                    )
                    edges.append({"id": "project-" + rid, "from": "project", "to": rid})
            doc = _document(nodes, edges, "ozagia")
            return {"doc": doc, "source": "ozagia", "revision": _revision(doc)}
        except ProjectionError:
            raise
        except Exception:
            _fail(502)
    if operation == "catalog" and args == {}:
        apps = db.execute(
            "SELECT a.id,a.kind,a.title,a.pin,a.resource FROM apps a JOIN grants g ON g.app=a.id WHERE g.name=? ORDER BY a.id LIMIT 100",
            (user,),
        ).fetchall()
        nodes = []
        for app, kind, title, pin, resource in apps:
            nodes.append(
                {
                    "id": "app-" + app,
                    "type": "rect",
                    "x": (len(nodes) % 5) * 190,
                    "y": (len(nodes) // 5) * 100,
                    "w": 155,
                    "h": 75,
                    "label": title,
                    "fill": "#dceeff",
                    "semantic": {
                        "type": kind,
                        "resource": resource,
                        "revision": pin,
                        "properties": {},
                    },
                }
            )
        doc = _document(nodes)
        return {"doc": doc, "source": "catalog", "revision": _revision(doc)}
    if operation in ("publish", "object"):
        key = args.get("key")
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", key):
            _fail()
        _auth(server, db, user, "draw")
        objects = Objects(root / "draw-objects.sqlite")
        bucket = "draw-" + hashlib.sha256(user.encode()).hexdigest()[:48]
        try:
            objects.create(bucket)
        except ObjectError:
            pass
        if operation == "object":
            try:
                item = objects.get(bucket, key)
            except ObjectError as e:
                _fail(e.status)
            try:
                value = json.loads(item["body"])
                doc = json.loads(_json(value["geometry"]))
                semantic = value.get("semantic", {})
                for element in doc["nodes"] + doc["edges"]:
                    if element["id"] in semantic:
                        element["semantic"] = semantic[element["id"]]
            except Exception:
                _fail(404)
            try:
                from .delivery_boards import _doc

                _doc(doc)
            except Exception:
                _fail(404)
            return {
                "doc": doc,
                "source": "object",
                "revision": value.get("revision"),
                "etag": item["etag"],
            }
        doc = args.get("doc")
        try:
            from .delivery_boards import _doc

            _doc(doc)
        except Exception:
            _fail()
        etag = args.get("etag")
        if etag is not None and (
            not isinstance(etag, str)
            or etag == "*"
            or not re.fullmatch(r'"[0-9a-fA-F]{64}"', etag)
        ):
            _fail()
        geometry = json.loads(_json(doc))
        semantic = {
            item["id"]: item.pop("semantic")
            for item in geometry["nodes"] + geometry["edges"]
            if "semantic" in item
        }
        raw = _json(
            {
                "version": 1,
                "semantic": semantic,
                "geometry": geometry,
                "revision": _revision(doc),
            }
        )
        try:
            result = objects.put(
                bucket,
                key,
                raw,
                content_type="application/json",
                if_none_match="*" if etag is None else None,
                if_match=etag if etag is not None else None,
            )
        except ObjectError as e:
            _fail(e.status)
        return {
            "doc": doc,
            "source": "object",
            "revision": _revision(doc),
            "etag": result["etag"],
        }
    if operation in ("graph", "seed") and set(args) == {"value"}:
        try:
            from .ocelot_data import Graph, Seed

            value = args["value"]
            native = (Graph if operation == "graph" else Seed).from_dict(value)
            if len(_json(value)) > MAX:
                _fail(413)
            return {"value": native.data, "revision": native.revision}
        except ProjectionError:
            raise
        except Exception:
            _fail()
    _fail()
