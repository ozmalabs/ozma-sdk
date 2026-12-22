# SPDX-License-Identifier: MIT
"""Create a validated, pin-bound recipe for admitting one workspace image."""

import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from .delivery import DDL, Image, admit, encode, validate, workspace_children


def create(image_path, pin, app_id, output_path):
    """Validate and admit the workspace in a disposable host, then summarize it."""
    image_path = Path(image_path)
    output_path = Path(output_path)
    with Image(image_path, pin=pin) as image:
        image.verify()
        resource = image.resolve("app:" + app_id)
        if resource.kind != "org.ozma.delivery/1" or resource.size > 65536:
            raise ValueError("invalid workspace manifest")
        app = json.loads(resource.read(0, resource.size))
        validate(app)
        if app["id"] != app_id or app["kind"] != "workspace":
            raise ValueError("image does not contain the requested workspace")
        children = workspace_children(image, app)
        hashes = {
            "app:" + app_id: hashlib.sha256(resource.read(0, resource.size)).hexdigest()
        }
        for key, child in children:
            entry = image.resolve(key)
            raw = entry.read(0, entry.size)
            hashes[key] = hashlib.sha256(raw).hexdigest()

    with tempfile.TemporaryDirectory(prefix="ozma-workspace-recipe-") as temporary:
        root = Path(temporary) / "host"
        root.mkdir(mode=0o700)
        with closing(sqlite3.connect(root / "host.sqlite")) as db:
            db.executescript(DDL)
            db.execute("INSERT INTO users VALUES(?,?,?)", ("recipe", "", app_id))
            initial_features = {
                (row[0], row[1])
                for row in db.execute(
                    "SELECT type,name FROM sqlite_master WHERE sql IS NOT NULL"
                )
            }
            db.commit()
        admit(
            root,
            image_path,
            pin,
            [app_id],
            ["recipe"],
            capabilities=("workspace", "document"),
        )
        with closing(sqlite3.connect(root / "host.sqlite")) as db:
            policies = (
                [
                    list(row)
                    for row in db.execute(
                        "SELECT workspace,NULL,binding,input,source_app,target_app,definition,capacity FROM incident_policy ORDER BY workspace,binding"
                    )
                ]
                if db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='incident_policy'"
                ).fetchone()
                else []
            )
            summaries = (
                [
                    list(row)
                    for row in db.execute(
                        "SELECT app,NULL,measure,revision FROM count_sources ORDER BY app,measure"
                    )
                ]
                if db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='count_sources'"
                ).fetchone()
                else []
            )
            features = sorted(
                row[0] + ":" + row[1]
                for row in db.execute(
                    "SELECT type,name FROM sqlite_master WHERE sql IS NOT NULL"
                )
                if (row[0], row[1]) not in initial_features
            )

    recipe = {
        "schema": "org.ozma.workspace-recipe/1",
        "pin": pin,
        "app": app_id,
        "resources": dict(sorted(hashes.items())),
        "policy": policies,
        "summaries": summaries,
        "features": features,
    }
    raw = encode(recipe)
    fd = os.open(output_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("pin")
    parser.add_argument("app")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        print(create(args.image, args.pin, args.app, args.output))
    except (OSError, KeyError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
