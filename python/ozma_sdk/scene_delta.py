"""Revision-bound incremental changes and offline preview for Ozma scenes."""

from copy import deepcopy
import hashlib, json

from .delta_difference import difference
from .scene import validate_scene

SCHEMA = "org.ozma.scene-delta/1"
EDITABLE = frozenset(("x", "y", "opacity", "scale", "rotation"))


def _checked(scene):
    return validate_scene(deepcopy(scene))


def _nodes(scene):
    return {node["id"]: node for node in scene["nodes"]}


def _revision(scene):
    return hashlib.sha256(
        json.dumps(scene, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def make_patch(before, after):
    old, new = _checked(before), _checked(after)
    edits = []
    old_nodes, new_nodes = _nodes(old), _nodes(new)
    if (
        old["width"] != new["width"]
        or old["height"] != new["height"]
        or list(old_nodes) != list(new_nodes)
    ):
        raise ValueError("scene structure changes require a new snapshot")
    for change in difference(old_nodes, new_nodes):
        ident, prop = change["path"]
        if prop not in EDITABLE:
            raise ValueError("scene structure changes require a new snapshot")
        edits.append(
            dict(
                node=ident,
                property=prop,
                before=change["before"][0],
                value=change["after"][0],
            )
        )
    if not edits:
        raise ValueError("empty scene patch")
    return {
        "schema": SCHEMA,
        "before": _revision(old),
        "after": _revision(new),
        "edits": edits,
    }


def apply_patch(scene, patch, authorize):
    """Authorize the exact revision-bound patch before applying any changes."""
    base = _checked(scene)
    if not callable(authorize):
        raise ValueError("authorize callback required")
    if (
        not isinstance(patch, dict)
        or set(patch) != {"schema", "before", "after", "edits"}
        or patch.get("schema") != SCHEMA
        or patch.get("before") != _revision(base)
        or not isinstance(patch.get("edits"), list)
        or not 1 <= len(patch["edits"]) <= 5120
        or patch.get("after") == patch.get("before")
    ):
        raise ValueError("stale or invalid scene patch")
    nodes = _nodes(base)
    seen = set()
    for edit in patch["edits"]:
        if (
            not isinstance(edit, dict)
            or set(edit) != {"node", "property", "before", "value"}
            or type(edit["node"]) != str
            or type(edit["property"]) != str
            or type(edit["before"]) not in (int, float)
            or edit["node"] not in nodes
            or edit["property"] not in EDITABLE
        ):
            raise ValueError("invalid scene edit")
        key = (edit["node"], edit["property"])
        if key in seen or nodes[edit["node"]][edit["property"]] != edit["before"]:
            raise ValueError("stale or duplicate scene edit")
        seen.add(key)
        nodes[edit["node"]][edit["property"]] = edit["value"]
    result = _checked(base)
    if _revision(result) != patch["after"]:
        raise ValueError("wrong resulting scene revision")
    if authorize(deepcopy(patch)) is not True:
        raise PermissionError("scene patch not authorized")
    return result


class OfflineScene:
    """Disconnected editable preview; conflicting local properties remain pending."""

    def __init__(self, scene):
        self.authoritative = _checked(scene)
        self.preview = deepcopy(self.authoritative)
        self.pending = {}
        self.seen = set()
        self.conflicts = set()

    def edit(self, node, property, value):
        if property not in EDITABLE or node not in _nodes(self.preview):
            raise ValueError("unsupported scene edit")
        base_node = _nodes(self.authoritative)[node]
        key = (node, property)
        candidate = deepcopy(self.preview)
        _nodes(candidate)[node][property] = value
        self.preview = _checked(candidate)
        if value == base_node[property]:
            self.pending.pop(key, None)
        else:
            self.pending[key] = (base_node[property], value)
        self.conflicts.discard(key)
        return deepcopy(self.preview)

    def reconcile(self, patch, authorize):
        if not isinstance(patch, dict):
            raise ValueError("invalid patch")
        fingerprint = json.dumps([patch.get("before"), patch.get("after")])
        if len(self.seen) >= 4096:
            raise ValueError("refresh scene snapshot")
        if fingerprint in self.seen:
            raise ValueError("replayed scene patch")
        updated = apply_patch(self.authoritative, patch, authorize)
        self.seen.add(fingerprint)
        self.authoritative = updated
        current = deepcopy(updated)
        nodes = _nodes(current)
        for key, (original, desired) in list(self.pending.items()):
            ident, prop = key
            actual = nodes[ident][prop]
            if actual == desired:
                del self.pending[key]
                self.conflicts.discard(key)
                continue
            if actual != original:
                self.conflicts.add(key)
            nodes[ident][prop] = desired
            self.pending[key] = (actual, desired)
        self.preview = _checked(current)
        return deepcopy(self.preview)
