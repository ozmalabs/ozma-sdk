import json
import unittest
from pathlib import Path

from ozma_sdk.world_view import CAPABILITIES, WorldViewError, validate, validate_json
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]


class WorldViewTest(unittest.TestCase):
    def setUp(self):
        self.good = json.loads((ROOT / "golden/world-view-v1-positive.json").read_text())

    def test_positive_shared_vector_and_schema(self):
        self.assertIs(validate(self.good, CAPABILITIES), self.good)
        schema = json.loads((ROOT.parent / "spec/schemas/core/world-view-v1.schema.json").read_text())
        self.assertEqual(set(schema["required"]), set(self.good))
        self.assertEqual(schema["$id"], self.good["schema"])
        Draft202012Validator(schema).validate(self.good)
        for vector in json.loads((ROOT / "golden/world-view-v1-negative.json").read_text()):
            with self.subTest(schema_vector=vector["case"]):
                self.assertFalse(Draft202012Validator(schema).is_valid(vector["envelope"]))

    def test_negative_shared_vectors(self):
        for vector in json.loads((ROOT / "golden/world-view-v1-negative.json").read_text()):
            with self.subTest(vector["case"]), self.assertRaises(WorldViewError):
                validate(vector["envelope"], CAPABILITIES)

    def test_capabilities_checked_independently(self):
        for supported in ({"camera/v1"}, {"environment/v1"}, set()):
            with self.subTest(supported=supported), self.assertRaises(WorldViewError):
                validate(self.good, supported)

    def test_duplicate_json_key(self):
        with self.assertRaises(WorldViewError):
            validate_json('{"schema":"org.ozma.world-view/1","schema":"bad"}', CAPABILITIES)


if __name__ == "__main__":
    unittest.main()
