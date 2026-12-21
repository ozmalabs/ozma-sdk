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
