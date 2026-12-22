import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator
from ozma_sdk.authored_world import AuthoredWorldError, validate
from ozma_sdk.authored_world import REQUIRED

ROOT = Path(__file__).resolve().parents[2]


class AuthoredWorldTest(unittest.TestCase):
    def setUp(self):
        self.good = json.loads((ROOT / "golden/authored-world-v1-positive.json").read_text())
        self.bad = json.loads((ROOT / "golden/authored-world-v1-negative.json").read_text())

    def test_shared_positive_and_schema(self):
        self.assertIs(validate(self.good, REQUIRED), self.good)
        schema = json.loads((ROOT.parent / "spec/schemas/core/authored-world-v1.schema.json").read_text())
        Draft202012Validator.check_schema(schema)
        self.assertTrue(Draft202012Validator(schema).is_valid(self.good))

    def test_shared_negative_vectors(self):
        for vector in self.bad:
            with self.subTest(vector["case"]), self.assertRaises(AuthoredWorldError):
                validate(vector["envelope"], REQUIRED)

    def test_capabilities_are_independently_required(self):
        for supported in (REQUIRED[:-1], (), ("landmarks/v1", "materials/v1")):
            with self.subTest(supported=supported), self.assertRaises(AuthoredWorldError):
                validate(self.good, supported)

    def test_limits(self):
        for field, count in (("landmarks", 65), ("materials", 17), ("scenes", 13)):
            value = json.loads(json.dumps(self.good))
            value[field] = (value[field] or ([{"name": "x"}] if field != "materials" else [{}])) * count
            with self.subTest(field=field), self.assertRaises(AuthoredWorldError):
                validate(value, REQUIRED)


if __name__ == "__main__":
    unittest.main()
