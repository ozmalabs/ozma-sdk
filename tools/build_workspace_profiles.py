#!/usr/bin/env python3
"""Regenerate the constrained native workspace admission profiles."""

import json
import hashlib, sqlite3, tempfile, sys, re
from ozma_sdk.delivery import init, admit, bundle
from ozma_sdk.ozmapack_ro import Image
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/delivery"
DEST = ROOT / "rust/crates/ozma-delivery/src/workspace-profiles.json"

profiles = {}
catalog = {}
for filename in (
    "provider-telemetry.json",
    "temperature-dispatch.json",
    "project.json",
):
    documents = json.loads((EXAMPLES / filename).read_text())
    if len(documents) != 1:
        raise SystemExit(f"expected exactly one workspace in {filename}")
    app = documents[0]
    if filename == "project.json":
        app["countPolicy"]["providers"].insert(0, "worker")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "host"
        image = Path(tmp) / "bundle"
        init(root, 10)
        pin = bundle(image, documents)["pin"]
        with sqlite3.connect(root / "host.sqlite") as db:
            old = {n for (n,) in db.execute("SELECT name FROM sqlite_master")}
            admit(
                root,
                image,
                pin,
                [app["id"]],
                ["alice"],
                capabilities=["workspace", "document"],
            )
            ddl = [
                re.sub(
                    r"^CREATE (TABLE|VIEW|TRIGGER|INDEX) ",
                    r"CREATE \1 IF NOT EXISTS ",
                    sql,
                )
                for name, sql in db.execute(
                    "SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY rowid"
                )
                if name not in old
            ]
            resources = {}
            features = [
                kind + ":" + name
                for kind, name in db.execute(
                    "SELECT type,name FROM sqlite_master WHERE sql IS NOT NULL ORDER BY rowid"
                )
                if name not in old
            ]
            catalog.update(zip(features, ddl, strict=True))
            if filename == "project.json":
                continue
            with Image(image, pin=pin) as pack:
                for (key,) in db.execute(
                    "SELECT resource FROM apps WHERE pin=?", (pin,)
                ):
                    entry = pack.resolve(key)
                    resources[key] = hashlib.sha256(
                        entry.read(0, entry.size)
                    ).hexdigest()
            policy = []
            if app["id"] == "freezer-dispatch":
                policy = [
                    list(row) for row in db.execute("SELECT * FROM incident_policy")
                ]
                policy[0][1] = None
            profiles[app["id"]] = dict(resources=resources, ddl=ddl, policy=policy)
rendered = json.dumps(profiles, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
schema = DEST.with_name("workspace-schema.json")
expected = json.dumps(list(catalog.items()), indent=2) + "\n"
if "--check" in sys.argv:
    if DEST.read_text() != rendered or schema.read_text() != expected:
        raise SystemExit("regenerate workspace profiles")
else:
    DEST.write_text(rendered)
    schema.write_text(expected)
