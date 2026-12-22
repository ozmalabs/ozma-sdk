"""Run one authorized workspace measurement in a separate local process."""

import argparse
import json
from contextlib import closing
from pathlib import Path

from .delivery import Image, connect, encode, identifier, workspace_children
from .delivery_intent import DATA_REVISION, workspace_snapshot


def publish(root, user, workspace, binding_id):
    if user == "guest":
        raise PermissionError("authenticated principal required")
    with closing(connect(root)) as db:
        db.execute("BEGIN")
        parent = db.execute(
            "SELECT pin,resource FROM apps JOIN grants ON id=app WHERE name=? AND id=? AND capability='workspace' AND kind='workspace'",
            (user, identifier(workspace)),
        ).fetchone()
        if not parent:
            raise PermissionError("workspace denied")
        pin, key = parent
        with Image(root / (pin + ".ozro"), pin=pin) as image:
            resource = image.resolve(key)
            app = json.loads(resource.read(0, resource.size))
            if app["id"] != workspace:
                raise ValueError("workspace mismatch")
            workspace_children(image, app)
        composition = app["composition"]
        if "worker" not in composition.get("countPolicy", {}).get("providers", []):
            raise PermissionError("worker not declared")
        binding = next(
            (
                b
                for b in composition["bindings"]
                if b["id"] == binding_id and b["type"] == "integer"
            ),
            None,
        )
        if not binding:
            raise ValueError("unknown count binding")
        target = next(
            m["target"] for m in composition["members"] if m["id"] == binding["source"]
        )
        scope = encode([user, target]).decode()
        # Only the source owner may request computation. Publication rechecks the
        # parent and source; target readers must separately hold both grants.
        query = """ FROM state s JOIN apps a ON s.app=a.id JOIN grants g ON g.app=a.id AND g.name=s.name
            WHERE s.name=? AND a.id=? AND a.pin=? AND a.resource=? AND a.kind='document' AND g.capability='document'
            AND EXISTS(SELECT 1 FROM apps JOIN grants ON id=app WHERE name=? AND id=? AND pin=? AND kind='workspace' AND capability='workspace')"""
        args = (
            user,
            target,
            pin,
            "surface:" + workspace + ":" + binding["source"],
            user,
            workspace,
            pin,
        )
        head = (
            "(SELECT point FROM delta_ledger WHERE scope=? ORDER BY seq DESC LIMIT 1)"
        )
        row = db.execute(
            "SELECT s.version," + head + ",s.value" + query, (scope, *args)
        ).fetchone()
        if not row or not row[1]:
            raise PermissionError("no authorized committed source")
        version, point, raw = row
        db.commit()
        total = workspace_snapshot(json.loads(raw), binding, version)
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT s.version," + head + query, (scope, *args)
        ).fetchone() != (version, point):
            raise PermissionError("source changed or revoked")
        db.execute(
            "INSERT OR REPLACE INTO count_worker VALUES(?,?,?,?,?,?,?,?)",
            (
                user,
                target,
                binding["measure"],
                pin,
                DATA_REVISION,
                version,
                point,
                total,
            ),
        )
        db.commit()
        return version


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    for field in ("user", "workspace", "binding_id"):
        parser.add_argument("--" + field.replace("_", "-"), required=True)
    try:
        print(json.dumps({"version": publish(**vars(parser.parse_args()))}))
    except (PermissionError, ValueError) as exc:
        parser.error(str(exc))
