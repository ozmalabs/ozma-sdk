# SPDX-License-Identifier: MIT
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[3]


class DeviceShapes(unittest.TestCase):
    def test_shapes(self):
        schema = json.loads((ROOT / 'spec/schemas/device/ir-v1.schema.json').read_text())
        Draft202012Validator.check_schema(schema)
        for case in json.loads((ROOT / 'conformance/golden/device-ir-shapes.json').read_text()):
            with self.subTest(case=case):
                validator = Draft202012Validator({'$defs': schema['$defs'], '$ref': '#/$defs/' + case['shape']})
                self.assertEqual(case['valid'], validator.is_valid(case['input']))
