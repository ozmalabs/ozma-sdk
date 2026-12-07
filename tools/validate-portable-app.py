# SPDX-License-Identifier: MIT
"""Validate draft portable-app v1 envelope documents."""

import argparse
import json
import math
import sys
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "spec/schemas/runtime/portable-app-v1.schema.json"


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_nonfinite(value):
    raise ValueError(f"non-finite JSON number is not permitted: {value}")


def load(path):
    return json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=_unique_object,
        parse_constant=_reject_nonfinite,
        parse_float=_finite_float,
    )

def _finite_float(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("number exceeds validator's finite floating-point range")
    return value


def validate(document):
    schema = load(SCHEMA_PATH)
    errors = [error.message for error in Draft202012Validator(schema).iter_errors(document)]
    if errors:
        return errors
    if document.get("schema") == "org.ozma.portable-app/1":
        capabilities = document.get("capabilities")
        if capabilities is not None:
            ids = [entry["id"] for entry in capabilities]
            if len(ids) != len(set(ids)):
                errors.append("capability IDs must be unique regardless of requirement marker")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("documents", nargs="+", type=Path)
    failed = False
    for path in parser.parse_args().documents:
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
