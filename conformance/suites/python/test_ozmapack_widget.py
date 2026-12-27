# SPDX-License-Identifier: MIT
import json
import pytest
from ozma_sdk.ozmapack_widget import create, inspect
from ozma_sdk.ozmapack import Package


def test_real_widget_set_roundtrip(tmp_path):
    from pathlib import Path

    source = Path(__file__).parents[3] / "examples/authoring/temperature-widgets.json"
    pack = tmp_path / "widgets.pack"
    receipt = create(pack, source.read_bytes())
    assert receipt["widgets"] == ["outdoor-temperature"]
    assert inspect(pack)["verified"] is True


def test_single_and_widget_set(tmp_path):
    one = {"id": "temp", "kind": "number"}
    p = tmp_path / "single"
    create(p, json.dumps(one).encode())
    assert inspect(p)["widgets"] == ["temp"]
    p = tmp_path / "set"
    source = {
        "schema": "org.ozma.authoring-package/1",
        "id": "set.x",
        "version": "1.0",
        "kind": "widget-set",
        "widgets": {"a": {"id": "a", "kind": "number"}},
    }
    create(p, json.dumps(source).encode())
    assert inspect(p)["version"] == "1.0"


def test_duplicate_keys_and_mismatch(tmp_path):
    with pytest.raises(ValueError, match="duplicate"):
        create(tmp_path / "dup", b'{"id":"x","id":"y"}')
    with pytest.raises(ValueError, match="match"):
        create(tmp_path / "bad", b'{"kind":"widget-set","widgets":{"x":{"id":"y"}}}')


def test_tampered_widget_rejected(tmp_path):
    p = tmp_path / "pack"
    create(p, b'{"id":"x","kind":"number"}')
    with Package.open(p, writable=True) as pack:
        with pack.workspace(expected=pack.head) as w:
            w.put(
                "widget:x",
                b'{"id":"other"}',
                rep="native",
                kind="org.ozma.widget-ir/1",
                metadata={"id": "x"},
            )
    with pytest.raises(ValueError, match="reconstruction"):
        inspect(p)


def test_membership_at_selected_generation(tmp_path):
    p = tmp_path / "widgets.pack"
    source = {
        "schema": "org.ozma.authoring-package/1",
        "id": "example.temperatures",
        "version": "1.0",
        "kind": "widget-set",
        "widgets": {
            key: {
                "id": key,
                "kind": "number",
                "binding": {"metric": key},
                "source": {"format": "ozma.widget-ir", "source_hash": "0" * 64},
            }
            for key in ("inside", "outside")
        },
    }
    old = create(p, json.dumps(source).encode())["head"]
    original = inspect(p, at=old)
    assert original["verified"] and original["widgets"] == ["inside", "outside"]
    with Package.open(p, writable=True) as pack:
        with pack.workspace(expected=old) as w:
            w.relate("relation:outside", "widget:outside", "member-of", "widget:inside")
        current = pack.head
        assert current != old

    with Package.open(p) as pack:
        pack.verify(expected=current)
        for key in ("authoring-source", "widget:inside", "widget:outside", "relation:inside"):
            before = pack.resolve(key, at=old)
            after = pack.resolve(key, at=current)
            assert before.revision == after.revision
            assert before.read(0, before.size) == after.read(0, after.size)
        for point, members in [(old, {"relation:inside", "relation:outside"}),
                               (current, {"relation:inside"})]:
            edges = pack.relationships("authoring-source", incoming=True, at=point)
            assert {r.resource_id for r in edges} == members
        for point in (None, current):
            with pytest.raises(ValueError, match="^widget graph membership missing: outside$"):
                inspect(pack, at=point)
        assert inspect(pack, at=old) == original
        assert pack.head == current
