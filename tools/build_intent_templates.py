#!/usr/bin/env python3
"""Generate fixed Rust delivery-intent record templates."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from ozma_sdk.delivery_intent import (
    DEFAULT_SAVE,
    records,
    workspace_records,
    document_commands,
    SURFACES,
    DATA_REVISION,
)

OUT = ROOT / "rust/crates/ozma-delivery/src/workspace-intent.json"


def build():
    docs = {}
    fourth = {}
    prior = {}
    second = {}
    for surface in ("rich-text", "spreadsheet", "presentation", "vector-canvas"):
        app = {
            "id": "template",
            "title": "Template",
            "kind": "document",
            "surface": surface,
            "files": [],
            "widgets": [],
        }
        fourth[surface] = records(app, operations="v4")
        docs[surface] = records(app, save_intent=DEFAULT_SAVE)
        prior[surface] = records(app, save_intent=DEFAULT_SAVE, operations="v1")
        second[surface] = records(app, save_intent=DEFAULT_SAVE, operations="v2")
    parent = {
        "id": "template",
        "kind": "workspace",
        "title": "Template",
        "files": [],
        "widgets": [],
        "composition": {
            "schema": "org.ozma.workspace/1",
            "selection": "local-exclusive",
            "members": [],
        },
    }
    return {
        "documents": docs,
        "fourthDocuments": fourth,
        "previousDocuments": prior,
        "secondDocuments": second,
        "thirdCanvas": records(
            dict(
                id="template",
                title="Template",
                kind="document",
                surface="vector-canvas",
                files=[],
                widgets=[],
            ),
            operations="v3",
        ),
        "thirdWriter": records(
            dict(
                id="template",
                title="Template",
                kind="document",
                surface="rich-text",
                files=[],
                widgets=[],
            ),
            operations="v3",
        ),
        "parent": workspace_records(parent),
        "commands": {k: document_commands(SURFACES[k]) for k in docs},
        "dataRevision": DATA_REVISION,
        "save": DEFAULT_SAVE,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    data = json.dumps(build(), indent=2, ensure_ascii=False) + "\n"
    if args.check:
        if not OUT.exists() or OUT.read_text() != data:
            raise SystemExit(
                "workspace-intent.json is stale; run tools/build_intent_templates.py"
            )
    else:
        OUT.write_text(data)


if __name__ == "__main__":
    main()
