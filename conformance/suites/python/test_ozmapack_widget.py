# SPDX-License-Identifier: MIT
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.ozmapack_widget import create, inspect
from ozma_sdk.ozmapack import Package


class TestOzmaPackWidget(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(TemporaryDirectory()))

    def test_real_widget_set_roundtrip(self):
        source = Path(__file__).parents[3] / "examples/authoring/temperature-widgets.json"
        pack = self.tmp_path / "widgets.pack"
        receipt = create(pack, source.read_bytes())
        self.assertTrue(receipt["widgets"] == ["outdoor-temperature"])
        self.assertTrue(inspect(pack)["verified"] is True)

    def test_single_and_widget_set(self):
        one = {"id": "temp", "kind": "number"}
        p = self.tmp_path / "single"
        create(p, json.dumps(one).encode())
        self.assertTrue(inspect(p)["widgets"] == ["temp"])
        p = self.tmp_path / "set"
        source = {
            "schema": "org.ozma.authoring-package/1",
            "id": "set.x",
            "version": "1.0",
            "kind": "widget-set",
            "widgets": {"a": {"id": "a", "kind": "number"}},
        }
        create(p, json.dumps(source).encode())
        self.assertTrue(inspect(p)["version"] == "1.0")

    def test_duplicate_keys_and_mismatch(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            create(self.tmp_path / "dup", b'{"id":"x","id":"y"}')
        with self.assertRaisesRegex(ValueError, "match"):
            create(self.tmp_path / "bad", b'{"kind":"widget-set","widgets":{"x":{"id":"y"}}}')

    def test_tampered_widget_rejected(self):
        p = self.tmp_path / "pack"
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
        with self.assertRaisesRegex(ValueError, "reconstruction"):
            inspect(p)

    def test_membership_at_selected_generation(self):
        p = self.tmp_path / "widgets.pack"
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
        self.assertTrue(original["verified"] and original["widgets"] == ["inside", "outside"])
        with Package.open(p, writable=True) as pack:
            with pack.workspace(expected=old) as w:
                w.relate("relation:outside", "widget:outside", "member-of", "widget:inside")
            current = pack.head
            self.assertTrue(current != old)

        with Package.open(p) as pack:
            pack.verify(expected=current)
            for key in ("authoring-source", "widget:inside", "widget:outside", "relation:inside"):
                before = pack.resolve(key, at=old)
                after = pack.resolve(key, at=current)
                self.assertTrue(before.revision == after.revision)
                self.assertTrue(before.read(0, before.size) == after.read(0, after.size))
            for point, members in [(old, {"relation:inside", "relation:outside"}),
                                   (current, {"relation:inside"})]:
                edges = pack.relationships("authoring-source", incoming=True, at=point)
                self.assertTrue({r.resource_id for r in edges} == members)
            for point in (None, current):
                with self.assertRaisesRegex(ValueError, "^widget graph membership missing: outside$"):
                    inspect(pack, at=point)
            self.assertTrue(inspect(pack, at=old) == original)
            self.assertTrue(pack.head == current)
