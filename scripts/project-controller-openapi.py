#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Project the SDK's reviewed HTTP operations from a pinned controller export."""

import argparse
from concurrent.futures import Future
import hashlib
import json
from pathlib import Path
from threading import Thread
import time
from urllib.error import HTTPError
from urllib.request import urlopen


RUNTIME_COMMIT = "3969e988afc4b21a97ff15249486edd9006317f7"
SOURCE_PATH = "docs/openapi-controller.json"
SOURCE_SHA256 = "e8e821b086b20e3d2cc0a703c1fffd19272a40a36a733d85487ff0f2e9c7322d"
SOURCE_URL = f"https://raw.githubusercontent.com/ozmalabs/ozma/{RUNTIME_COMMIT}/{SOURCE_PATH}"
DOWNLOAD_TIMEOUT = 30
SNAPSHOT = Path(__file__).resolve().parents[1] / "spec/openapi/controller-v1.json"

# Publication policy only. Route and model definitions come from FastAPI.
PUBLIC_OPERATIONS = {
    "/health": ("get",),
    "/api/v1/auth/token": ("post",),
    "/api/v1/cameras": ("get",),
    "/api/v1/guests": ("get",),
    "/api/v1/guests/invite": ("post",),
    "/api/v1/guests/invite/{invite_id}": ("get", "delete"),
    "/api/v1/nodes": ("get",),
    "/api/v1/nodes/{node_id}": ("get",),
    "/api/v1/notifications": ("get",),
    "/api/v1/notifications/{notification_id}/read": ("post",),
    "/api/v1/push/register": ("post",),
    "/api/v1/push/unregister": ("delete",),
    "/api/v1/scenarios": ("get",),
    "/api/v1/scenarios/{scenario_id}": ("get",),
}
SCHEMA_PREFIX = "#/components/schemas/"
METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}


def schema_references(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"example", "examples", "$dynamicRef", "security", "servers"}:
                raise ValueError(f"review {key} before publishing it")
            if key == "default" and item not in (None, {}):
                raise ValueError("review nonempty defaults before publishing them")
            if key == "$ref":
                if not item.startswith(SCHEMA_PREFIX) or "/" in item[len(SCHEMA_PREFIX):]:
                    raise ValueError(f"unsupported reference: {item}")
                yield item[len(SCHEMA_PREFIX):]
            else:
                yield from schema_references(item)
    elif isinstance(value, list):
        for item in value:
            yield from schema_references(item)


def project(source):
    if {"security", "servers"} & source.keys():
        raise ValueError("review export-wide security and server declarations before publishing")

    paths = {}
    for path, methods in PUBLIC_OPERATIONS.items():
        item = source["paths"][path]
        paths[path] = {key: value for key, value in item.items() if key not in METHODS}
        for method in methods:
            # FastAPI copies runtime handler docstrings into this field.
            paths[path][method] = {
                key: value for key, value in item[method].items() if key != "description"
            }

    schemas = {}
    pending = set(schema_references(paths))
    while pending:
        name = pending.pop()
        schema = {
            key: value
            for key, value in source["components"]["schemas"][name].items()
            if key != "description"
        }
        schemas[name] = schema
        pending.update(set(schema_references(schema)) - schemas.keys())

    return {
        "openapi": source["openapi"],
        "info": {key: source["info"][key] for key in ("title", "version")},
        "paths": paths,
        "components": {"schemas": schemas},
        "x-ozma-source": {
            "commit": RUNTIME_COMMIT,
            "path": SOURCE_PATH,
            "repository": "https://github.com/ozmalabs/ozma",
            "sha256": SOURCE_SHA256,
        },
    }


def download():
    # urllib's socket timeout does not bound DNS or a slowly streaming body.
    # Keep the CLI's entire download, including backoff, within one deadline.
    deadline = time.monotonic() + DOWNLOAD_TIMEOUT

    def fetch(result, timeout):
        try:
            with urlopen(SOURCE_URL, timeout=timeout) as response:
                raw = response.read()
        except Exception as exc:
            result.set_exception(exc)
        else:
            result.set_result(raw)

    for delay in (1, 2, None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("controller export download timed out")
        result = Future()
        Thread(target=fetch, args=(result, remaining), daemon=True).start()
        try:
            return result.result(timeout=max(0, deadline - time.monotonic()))
        except HTTPError as exc:
            exc.close()
            if (exc.code not in (502, 503, 504) or delay is None
                    or time.monotonic() + delay >= deadline):
                raise
            time.sleep(delay)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="local copy of the pinned export")
    parser.add_argument("--check", action="store_true", help="fail if the snapshot differs")
    args = parser.parse_args()

    if args.source is None:
        raw = download()
    else:
        raw = args.source.read_bytes()

    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        parser.error(f"source SHA-256 does not match runtime commit {RUNTIME_COMMIT}")
    snapshot = project(json.loads(raw))
    text = json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    expected = text.encode("utf-8")
    if args.check:
        if not SNAPSHOT.exists() or SNAPSHOT.read_bytes() != expected:
            parser.error(f"{SNAPSHOT} differs; run {Path(__file__).name} to regenerate")
    else:
        SNAPSHOT.write_bytes(expected)


if __name__ == "__main__":
    main()
