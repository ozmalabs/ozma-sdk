# SPDX-License-Identifier: MIT
"""Validate draft widget sets and apps against the local SDK contracts."""

import argparse
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource


SCHEMAS = Path(__file__).resolve().parents[1] / "spec" / "schemas" / "display"


def load(path):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)


def validate(document):
    package = load(SCHEMAS / "authoring-package-v1.schema.json")
    widget = load(SCHEMAS / "ir-v1.schema.json")
    registry = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in (package, widget)
    )
    validator = Draft202012Validator(package, registry=registry)
    errors = [f"{error.json_path}: {error.message}" for error in validator.iter_errors(document)]
    if errors:
        return errors

    widgets = document["widgets"]
    bindings = document.get("bindings", {})
    for key, entry in widgets.items():
        if key != entry["id"]:
            errors.append(f"widget key {key!r} does not match its id {entry['id']!r}")
        if document["kind"] != "app":
            continue
        source = entry["binding"].get("source")
        if source is not None and bindings.get(source, {}).get("kind") not in {"read", "subscribe"}:
            errors.append(f"widget {key!r} has no read or subscribe binding {source!r}")
        for action in entry.get("actions", []):
            action_key = action["key"]
            if bindings.get(action_key, {}).get("kind") != "intent":
                errors.append(f"widget {key!r} has no intent binding {action_key!r}")
    for key, window in document.get("windows", {}).items():
        for widget_id in window["widgets"]:
            if widget_id not in widgets:
                errors.append(f"window {key!r} references unknown widget {widget_id!r}")
    representation = document.get("representation", {})
    variants = representation.get("variants", {})
    for key, variant in variants.items():
        if document["kind"] == "app" and variant.get("window") not in document["windows"]:
            errors.append(f"variant {key!r} must reference an existing app window")
        if document["kind"] == "widget-set" and "window" in variant:
            errors.append(f"widget-set variant {key!r} must not reference an app window")
        for widget_id in variant["widgets"]:
            if widget_id not in widgets:
                errors.append(f"variant {key!r} references unknown widget {widget_id!r}")
    for key in representation.get("fallback_order", []):
        if key not in variants:
            errors.append(f"fallback references unknown variant {key!r}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", nargs="+", type=Path)
    failed = False
    for path in parser.parse_args().packages:
        try:
            errors = validate(load(path))
        except (OSError, ValueError) as error:
            errors = [str(error)]
        for error in errors:
            print(f"{path}: {error}", file=sys.stderr)
        if errors:
            failed = True
        else:
            print(f"{path}: valid")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
