# SPDX-License-Identifier: MIT
"""Trusted bridge from OzmaDraw workflow documents to durable local workflows.

Document data is treated only as intent: executable behavior is always supplied by
trusted local callers through ``handlers``.
"""

import hashlib
import json
import sqlite3
from contextlib import closing

from .delta_workflow import Workflow

_MAX_NODES = 256
_MAX_EDGES = 1024


def _json_value(value):
    try:
        encoded = json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        return json.loads(encoded)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("workflow semantics must be finite JSON data") from exc


def plan(doc):
    """Validate a workflow profile and return deterministic dependencies/order/digest."""
    if not isinstance(doc, dict) or doc.get("profile") != "workflow":
        raise ValueError("expected OzmaDraw workflow profile document")
    flow = doc
    nodes, edges = flow.get("nodes"), flow.get("edges")
    if not isinstance(nodes, list) or not nodes or len(nodes) > _MAX_NODES:
        raise ValueError("invalid or oversized workflow nodes")
    if not isinstance(edges, list) or len(edges) > _MAX_EDGES:
        raise ValueError("invalid or oversized workflow edges")
    node_records = {}
    for node in nodes:
        if (
            not isinstance(node, dict)
            or not isinstance(node.get("id"), str)
            or not node["id"].strip()
        ):
            raise ValueError("invalid workflow node")
        ident = node["id"]
        sem = node.get("semantic", {})
        if (
            ident in node_records
            or not isinstance(node.get("label"), str)
            or not isinstance(sem, dict)
        ):
            raise ValueError("duplicate or invalid workflow node")
        node_records[ident] = {
            "id": ident,
            "label": node["label"],
            "semantic": _json_value(sem),
        }
    dependencies = {ident: [] for ident in node_records}
    edge_records, edge_ids, pairs = [], set(), set()
    for edge in edges:
        if not isinstance(edge, dict):
            raise ValueError("invalid workflow edge")
        eid, src, dst = edge.get("id"), edge.get("from"), edge.get("to")
        if not isinstance(eid, str) or not eid or eid in edge_ids:
            raise ValueError("duplicate or invalid edge id")
        if (
            not isinstance(src, str)
            or not isinstance(dst, str)
            or src not in node_records
            or dst not in node_records
            or src == dst
        ):
            raise ValueError("dangling or self workflow edge")
        if (src, dst) in pairs:
            raise ValueError("duplicate workflow edge pair")
        pairs.add((src, dst))
        if not isinstance(edge.get("label"), str):
            raise ValueError("invalid edge label")
        sem = edge.get("semantic", {})
        if not isinstance(sem, dict):
            raise ValueError("invalid edge semantic")
        edge_ids.add(eid)
        dependencies[dst].append(src)
        edge_records.append(
            {
                "id": eid,
                "from": src,
                "to": dst,
                "label": edge["label"],
                "semantic": _json_value(sem),
            }
        )
    dependencies = {k: sorted(dependencies[k]) for k in sorted(dependencies)}
    # Kahn traversal with lexical tie-breaking.
    remaining = {k: set(v) for k, v in dependencies.items()}
    order = []
    while remaining:
        ready = sorted(k for k, parents in remaining.items() if not parents)
        if not ready:
            raise ValueError("workflow cycle")
        for ident in ready:
            order.append(ident)
            del remaining[ident]
        for parents in remaining.values():
            parents.difference_update(ready)
    canonical = {
        "nodes": sorted(node_records.values(), key=lambda n: n["id"]),
        "edges": sorted(edge_records, key=lambda e: e["id"]),
    }
    digest = hashlib.sha256(
        json.dumps(
            canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()
    return {"dependencies": dependencies, "order": order, "digest": digest}


def execute(path, run_id, doc, *, expected_digest, handlers, authorize):
    """Run only locally supplied handlers after per-node explicit digest approval."""
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("run_id must be nonblank")
    result = plan(doc)
    if expected_digest != result["digest"]:
        raise ValueError("workflow digest mismatch")
    if (
        not isinstance(handlers, dict)
        or set(handlers) != set(result["order"])
        or not all(callable(h) for h in handlers.values())
    ):
        raise ValueError("expected exactly one trusted handler per workflow node")
    if not callable(authorize):
        raise ValueError("expected an authorization callback")
    # Bind the complete intent digest independently of delta_workflow's dependency-only recipe.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS draw_workflow_bindings(run TEXT PRIMARY KEY, digest TEXT NOT NULL)"
        )
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute(
            "SELECT digest FROM draw_workflow_bindings WHERE run=?", (run_id,)
        ).fetchone()
        if prior is None:
            db.execute(
                "INSERT INTO draw_workflow_bindings VALUES (?, ?)",
                (run_id, result["digest"]),
            )
        elif prior[0] != result["digest"]:
            raise ValueError("workflow intent changed for run")
    workflow = Workflow(path, run_id, result["dependencies"])

    def approved_handler(name):
        def invoke():
            if authorize(name, result["digest"]) is not True:
                raise PermissionError("workflow node not approved")
            value = handlers[name]()
            if type(value) is not bool:
                raise ValueError("expected explicit operation outcome")
            return value

        return invoke

    return workflow.run({name: approved_handler(name) for name in result["order"]})
