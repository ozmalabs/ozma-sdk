# SPDX-License-Identifier: MIT
"""Explicit, pinned, read-only OzmaPack exchanges for widget documents."""

import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from .delta_difference import apply_difference, difference
from .widget_archive import _text
from .widget_models import validate_model

SCHEMA = "org.ozma.widget-sync/1"
MAX_BYTES = 2 * 1024 * 1024


def _body(model):
    return json.dumps(
        model,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _hash(model):
    return hashlib.sha256(_body(model).encode()).hexdigest()


def export(store, path, *, bases, authorize=False):
    """Create a pinned exchange containing only changed documents.

    ``bases`` maps document ids to peer snapshots (``None`` for absent, otherwise
    dictionaries containing ``version`` and ``model``). Authorization is explicit;
    this function never opens a network connection.
    """
    if authorize is not True:
        raise PermissionError("explicit exchange authorization required")
    if type(bases) is not dict or len(bases) > 128:
        raise ValueError("base snapshot map required")
    entries = []
    store.db.execute("BEGIN")
    try:
        for ident, base in bases.items():
            current = store.load(ident)
            if not current:
                continue
            if base is not None and (
                type(base) is not dict
                or set(base) != {"version", "model"}
                or type(base["version"]) is not int
                or base["version"] < 1
            ):
                raise ValueError("invalid base snapshot")
            prior = 0 if base is None else base["version"]
            old = {} if base is None else validate_model(base["model"])
            if prior == current["version"] and old == current["model"]:
                continue
            digest = _hash(old) if prior else None
            predecessor = store.db.execute(
                "SELECT predecessor FROM documents WHERE id=?", (ident,)
            ).fetchone()[0]
            if prior and (prior + 1 != current["version"] or digest != predecessor):
                raise ValueError("divergent base; use separate recovery store")
            entries.append(
                {
                    "id": ident,
                    "base_version": prior,
                    "base_hash": digest,
                    "version": current["version"],
                    "predecessor": predecessor,
                    "result_hash": _hash(current["model"]),
                    "edits": difference(old, current["model"]),
                }
            )
    finally:
        store.db.rollback()
    payload = {
        "schema": SCHEMA,
        "principal": store.principal,
        "app_id": store.app_id,
        "documents": entries,
    }
    raw = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    if len(raw) > MAX_BYTES:
        raise ValueError("exchange too large")
    from .ozmapack import Package
    from .ozmapack_ro import export as pack_export

    path = Path(path)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp) / "pack"
        with Package.create(
            Path(tmp) / "source", package_id="org.ozma.widget-sync"
        ) as pack:
            with pack.workspace(expected=pack.head) as tx:
                tx.put("widget-sync", raw, rep="native", kind=SCHEMA)
            result = pack_export(pack, stage, expected=pack.head)
        os.chmod(stage, 0o600)
        os.link(stage, path)
    return result["pin"]


def apply(
    store, path, *, pin, expected_bases, conflict_dir, authorize=False, history=None
):
    """Validate and atomically apply an exchange; preserve conflicting packs privately."""
    if authorize is not True:
        raise PermissionError("explicit exchange authorization required")
    from .ozmapack_ro import Image

    path = Path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > 4 * MAX_BYTES:
        raise ValueError("invalid exchange")
    if not isinstance(pin, str) or not re.fullmatch("[0-9a-f]{64}", pin):
        raise ValueError("pin required")
    # Verify and preserve the same bytes even if the transport path changes.
    with path.open("rb") as stream:
        content = stream.read(4 * MAX_BYTES + 1)
    if len(content) > 4 * MAX_BYTES:
        raise ValueError("exchange too large")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "image"
        copy.write_bytes(content)
        with Image(copy, pin=pin) as image:
            image.verify()
            resource = image.resolve("widget-sync")
            if resource.kind != SCHEMA or resource.size > MAX_BYTES:
                raise ValueError("invalid exchange resource")
            doc = json.loads(resource.read(0, resource.size))
    if (
        not isinstance(doc, dict)
        or set(doc) != {"schema", "principal", "app_id", "documents"}
        or doc["schema"] != SCHEMA
        or doc["principal"] != store.principal
        or doc["app_id"] != store.app_id
    ):
        raise ValueError("exchange scope mismatch")
    entries = doc["documents"]
    if type(entries) != list or len(entries) > 128 or type(expected_bases) != dict:
        raise ValueError("invalid exchange document set")
    seen = set()
    store.db.execute("BEGIN IMMEDIATE")
    try:
        for e in entries:
            if not isinstance(e, dict) or set(e) != {
                "id",
                "base_version",
                "base_hash",
                "version",
                "predecessor",
                "result_hash",
                "edits",
            }:
                raise ValueError("invalid exchange entry")
            ident = _text(e["id"], "document id")
            base = e["base_version"]
            version = e["version"]
            prev = e["predecessor"]
            if (
                ident in seen
                or type(base) != int
                or type(version) != int
                or not 0 <= base < version < 2**63
                or (base and version != base + 1)
            ):
                raise ValueError("invalid version")
            seen.add(ident)
            if (version == 1 and prev is not None) or (
                version > 1
                and (
                    not isinstance(prev, str) or not re.fullmatch("[0-9a-f]{64}", prev)
                )
            ):
                raise ValueError("invalid predecessor")
            if e["base_hash"] != (prev if base else None) or _body(
                expected_bases.get(ident)
            ) != _body({"version": base, "hash": e["base_hash"]}):
                raise ValueError("unexpected base")
            current = store.load(ident)
            actual = current["version"] if current else 0
            old = current["model"] if current else {}
            if (
                actual == version
                and _hash(old) == e["result_hash"]
                and store.db.execute(
                    "SELECT predecessor FROM documents WHERE id=?", (ident,)
                ).fetchone()[0]
                == prev
            ):
                continue
            if actual != base or (base and _hash(old) != prev):
                raise Conflict("conflicting document: " + ident)
            if not isinstance(e["edits"], list) or len(e["edits"]) > 32:
                raise ValueError("invalid delta")
            model = validate_model(apply_difference(old, e["edits"]))
            if _hash(model) != e["result_hash"]:
                raise ValueError("invalid result hash")
            if history is not None:
                if history.store is not store or version != base + 1:
                    raise ValueError("contiguous owner history required")
                history._save_locked(ident, model, base)
            else:
                store._save_locked(ident, model, base)
            if not base and version > 1:
                store.db.execute(
                    "UPDATE documents SET version=?,predecessor=? WHERE id=?",
                    (version, prev, ident),
                )
        if seen != set(expected_bases):
            raise ValueError("exact base map required")
        store.db.commit()
    except BaseException as error:
        store.db.rollback()
        if isinstance(error, Conflict):
            _retain(content, Path(conflict_dir))
        raise
    return len(seen)


class Conflict(ValueError):
    """The destination has changed independently."""


def _retain(content, directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (
        directory.is_symlink()
        or directory.stat().st_uid != os.geteuid()
        or directory.stat().st_mode & 0o077
    ):
        raise PermissionError("private conflict directory required")
    target = directory / (hashlib.sha256(content).hexdigest() + ".ozpk")
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        stage = Path(tmp) / "content"
        stage.write_bytes(content)
        stage.chmod(0o600)
        try:
            os.link(stage, target)
        except FileExistsError:
            if (
                target.is_symlink()
                or target.stat().st_size != len(content)
                or target.read_bytes() != content
            ):
                raise
