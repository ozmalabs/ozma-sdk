# SPDX-License-Identifier: MIT
"""Closed declarative record schema. No executable expressions in a manifest."""

from datetime import date
import json
import math
import re


def require(condition):
    if not condition:
        raise ValueError("invalid record schema or transition")


def number(value):
    return (
        type(value) in (int, float)
        and abs(value) <= 9007199254740991
        and math.isfinite(value)
    )


def schema(app):
    fields = app.get("fields")
    require(isinstance(fields, list) and 1 <= len(fields) <= 32)
    by_id = {}
    for f in fields:
        k = f["id"]
        kind = f["type"]
        require(
            isinstance(k, str)
            and re.fullmatch("[a-z][a-z0-9_]{0,47}", k)
            and k not in ("id", "constructor", "prototype")
            and k not in by_id
        )
        require(
            isinstance(f["label"], str)
            and 0 < len(f["label"]) <= 80
            and kind in ("text", "number", "date", "choice", "reference")
        )
        require(type(f.get("required", False)) is bool)
        if kind == "choice":
            opts = f["options"]
            require(
                isinstance(opts, list)
                and 1 <= len(opts) <= 64
                and all(isinstance(s, str) and 0 < len(s) <= 80 for s in opts)
                and len(set(opts)) == len(opts)
            )
        if kind == "number":
            low = f.get("min", -9007199254740991)
            high = f.get("max", 9007199254740991)
            require(number(low) and number(high) and low <= high)
        by_id[k] = f
    transitions = app.get("transitions", [])
    require(isinstance(transitions, list) and len(transitions) <= 128)
    for t in transitions:
        f = by_id[t["field"]]
        require(
            f["type"] == "choice"
            and all(t[k] in f["options"] for k in ("from", "to"))
            and isinstance(t["label"], str)
            and bool(t["label"])
        )
    return by_id


def records(app, value, previous):
    fields = schema(app)
    rows = json.loads(value)
    old = {r["id"]: r for r in json.loads(previous or "[]")}
    require(isinstance(rows, list) and len(rows) <= 512)
    ids = set()
    for r in rows:
        uid = r["id"]
        require(
            isinstance(uid, str)
            and re.fullmatch("[A-Za-z0-9_-]{1,64}", uid)
            and uid not in ids
            and set(r) <= set(fields) | {"id"}
        )
        ids.add(uid)
    for r in rows:
        for k, f in fields.items():
            v = r.get(k, "")
            kind = f["type"]
            rules = [t for t in app.get("transitions", []) if t["field"] == k]
            if rules:
                prior = old.get(r["id"], {}).get(k)
                require(
                    v == f["options"][0]
                    if prior is None
                    else v == prior
                    or any(t["from"] == prior and t["to"] == v for t in rules)
                )
            if v is None or v == "":
                require(not f.get("required"))
                continue
            if kind == "number":
                require(number(v) and f.get("min", v) <= v <= f.get("max", v))
                continue
            require(
                isinstance(v, str)
                and len(v) <= 4096
                and (not f.get("required") or v.strip())
            )
            if kind == "date":
                require(date.fromisoformat(v).isoformat() == v)
            if kind == "choice":
                require(v in f["options"])
            if kind == "reference":
                require(v in ids and v != r["id"])
