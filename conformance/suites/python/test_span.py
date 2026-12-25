# SPDX-License-Identifier: MIT
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator
from ozma_sdk.span import SCHEMA, SpanError, validate, validate_json

ROOT = Path(__file__).resolve().parents[2]


def golden(name):
    return json.loads((ROOT / f"golden/span-v1-{name}.json").read_text())


class SpanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema = json.loads((ROOT.parent / "spec/schemas/core/span-v1.schema.json").read_text())
        Draft202012Validator.check_schema(schema)
        cls.schema = Draft202012Validator(schema)
        cls.good = golden("positive")
        cls.correlated = golden("correlated")

    def accept(self, event):
        self.schema.validate(event)
        self.assertIs(validate(event), event)
        self.assertEqual(validate_json(json.dumps(event)), event)

    def reject(self, event, semantic=False):
        self.assertEqual(self.schema.is_valid(event), semantic, event)
        with self.assertRaises(SpanError):
            validate(event)

    def test_vectors(self):
        self.assertEqual(self.schema.schema["$id"], SCHEMA)
        self.assertEqual(set(self.schema.schema["required"]), set(self.good))
        self.accept(self.good)
        self.accept(self.correlated)
        for vector in golden("negative"):
            with self.subTest(vector["case"]):
                self.reject(vector["envelope"], semantic=vector["case"] == "self predecessor")

    def test_closed_objects(self):
        for key in self.good:
            self.reject({k: v for k, v in self.good.items() if k != key})
        graph = self.good["graph"]
        for key in graph:
            self.reject(dict(self.good, graph={k: v for k, v in graph.items() if k != key}))
        self.reject(dict(self.good, graph=dict(graph, url="local")))
        for key in ("source", "revision"):
            raw = json.dumps(self.good).replace(f'"{key}":', f'"{key}":null,"{key}":')
            with self.assertRaises(SpanError):
                validate_json(raw)
        self.reject(dict(self.good, schema="org.ozma.span/2"))

    def test_vocabularies(self):
        for key, definition in self.schema.schema["properties"].items():
            if "enum" in definition:
                for choice in definition["enum"]:
                    self.accept({**self.good, key: choice})
                self.reject({**self.good, key: "unsupported"})

    def test_ids(self):
        for value in ("", "_svc", "svc/boot", "a\n", "é", "a" * 129, 1, None):
            for key in ("source", "epoch", "id", "occurrence", "attempt", "edge", "actor"):
                self.reject({**self.good, key: value})
            for key in self.good["graph"]:
                self.reject(dict(self.good, graph={**self.good["graph"], key: value}))
        self.accept(dict(self.good, actor="9_.:-" + "x" * 123))

    def test_predecessors(self):
        refs = [f"svc/boot2/e{i}" for i in range(128)]
        self.accept(dict(self.good, predecessors=refs))
        self.accept(dict(self.good, predecessors=["/".join(["z" * 128] * 3)]))
        for bad in (refs + ["a/b/c"], ["a/b/c/d"], ["/b/c"], ["a/b/c\n"],
                    ["a/b/" + "c" * 129], [{}], "a/b/c", None):
            self.reject(dict(self.good, predecessors=bad))
        self.reject(dict(self.correlated, predecessors=refs[:2] + ["viewer/boot2/e1"]), semantic=True)

    def test_timestamps(self):
        for key in ("time_ns", "observed_ns"):
            for bad in (1, "0", "01", "1.0", "1\n", "+1", "1٢", "9" * 21, str(2**64)):
                self.reject({**self.good, key: bad})
            self.accept({**self.good, key: "1"})
        # Check every decimal prefix at the schema's unsigned 64-bit boundary.
        maximum = str(2**64 - 1)
        for i in range(len(maximum)):
            for digit in "0123456789":
                value = maximum[:i] + digit + maximum[i+1:]
                check = self.accept if value[0] != "0" and value <= maximum else self.reject
                check(dict(self.good, time_ns=value))

    def test_context(self):
        for key, size in (("trace_id", 32), ("span_id", 16)):
            self.reject({k: v for k, v in self.correlated.items() if k != key})
            for value in ("0" * size, "A" * size, "g" * size, "1" * (size - 1),
                          "1" * (size + 1), "1" * size + "\n", None):
                self.reject({**self.correlated, key: value})
