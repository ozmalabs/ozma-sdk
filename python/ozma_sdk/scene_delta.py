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


class PreviewStore:
    """Persist disconnected edits separately from authoritative scene storage."""

    def __init__(self, db, principal_for_session, authorize):
        self.db = db
        self.identity = principal_for_session
        self.authorize = authorize
        db.execute(
            "CREATE TABLE IF NOT EXISTS scene_previews(principal TEXT,resource TEXT,version INTEGER,body TEXT,PRIMARY KEY(principal,resource)) WITHOUT ROWID"
        )

    def _scope(self, session, resource, operation):
        principal = self.identity(session)
        if (
            any(
                type(k) != str or not k.strip() or len(k) > 256
                for k in (principal, resource)
            )
            or self.authorize(principal, resource, operation) is not True
        ):
            raise PermissionError("preview access denied")
        return principal, resource

    def save(self, session, resource, offline, *, expected_version):
        if type(expected_version) != int or not 0 <= expected_version < 2**63 - 1:
            raise ValueError("invalid version")
        if self.db.in_transaction:
            raise ValueError("independent preview transaction required")
        scope = self._scope(session, resource, "save")
        body = json.dumps(
            dict(
                base=_revision(offline.authoritative),
                pending=[
                    [node, prop, value, (node, prop) in offline.conflicts]
                    for (node, prop), (_, value) in sorted(offline.pending.items())
                ],
                seen=sorted(offline.seen),
            ),
            allow_nan=False,
            separators=(",", ":"),
        )
        if len(body) > 2**21:
            raise ValueError("preview too large")
        with self.db:
            if expected_version == 0:
                row = self.db.execute(
                    "INSERT OR IGNORE INTO scene_previews VALUES(?,?,1,?)",
                    (*scope, body),
                )
            else:
                row = self.db.execute(
                    "UPDATE scene_previews SET version=version+1,body=? WHERE principal=? AND resource=? AND version=?",
                    (body, *scope, expected_version),
                )
            if row.rowcount != 1:
                raise ValueError("stale preview version")
        return expected_version + 1

    def restore(self, session, resource, authoritative):
        scope = self._scope(session, resource, "read")
        row = self.db.execute(
            "SELECT version,body FROM scene_previews WHERE principal=? AND resource=?",
            scope,
        ).fetchone()
        offline = OfflineScene(authoritative)
        if row is None:
            return 0, offline
        data = json.loads(row[1])
        if data["base"] != _revision(offline.authoritative):
            raise ValueError("restore requires original authoritative snapshot")
        nodes = _nodes(offline.preview)
        for node, prop, value, conflict in data["pending"]:
            if node not in nodes or prop not in EDITABLE:
                raise ValueError("invalid preview")
            offline.pending[node, prop] = (nodes[node][prop], value)
            nodes[node][prop] = value
            if conflict:
                offline.conflicts.add((node, prop))
        offline.preview = _checked(offline.preview)
        offline.seen = set(data["seen"])
        return row[0], offline
