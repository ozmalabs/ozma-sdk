# SPDX-License-Identifier: MIT
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest

from jsonschema import Draft202012Validator
from ozma_sdk.cooked_view import CAPABILITIES, CookedViewError, validate, validate_json
from examples.cooked_preview import apply_view, clip, load, project

ROOT = Path(__file__).resolve().parents[3]


def golden(name):
    return json.loads((ROOT / 'conformance/golden' / (name + '.json')).read_text())


class CookedTest(unittest.TestCase):
    def setUp(self):
        self.good = golden('cooked-view-v1-positive')[0]

    def test_vectors(self):
        schema = json.loads((ROOT / 'spec/schemas/core/cooked-view-v1.schema.json').read_text())
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        for record in golden('cooked-view-v1-positive'):
            validator.validate(record)
            self.assertIs(validate(record, CAPABILITIES), record)
        for case in golden('cooked-view-v1-negative'):
            with self.subTest(case=case['case']):
                self.assertFalse(validator.is_valid(case['envelope']))
                with self.assertRaises(CookedViewError):
                    validate(case['envelope'], CAPABILITIES)
        for caps in ([], ['flat-mesh/v1'], ['perspective/v1']):
            with self.assertRaises(CookedViewError):
                validate(self.good, caps)
        with self.assertRaises(CookedViewError):
            validate_json('{"revision":2,' + json.dumps(self.good)[1:], CAPABILITIES)

    def test_loss_report(self):
        view = golden('world-view-v1-positive')
        converted, report = apply_view(self.good, view)
        self.assertEqual(converted['camera']['yaw'], view['camera']['yaw'])
        self.assertIn('environment.light', report['dropped'])
        world = golden('authored-world-v1-positive')
        converted, report = apply_view(self.good, world, 'Overview')
        self.assertIn('landmarks', report['dropped'])
        self.assertIn('fov_y_deg', report['baseline'])
        with self.assertRaises(ValueError):
            apply_view(self.good, world, 'missing')

    def test_asset_and_projection(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for x in (0, float('nan')):
                data = struct.pack('<13f', x, 0, 1, 1, 0, 1, 0, 1, 1, 1, 0, 0, 0)
                digest = hashlib.sha256(data).hexdigest()
                self.good['mesh']['sha256'] = digest
                (folder / 'scene.json').write_text(json.dumps(self.good))
                path = folder / (digest + '.bin')
                path.write_bytes(data)
                if x == 0:
                    scene, mesh = load(folder)
                    self.assertEqual(data, mesh)
                    point = project(scene['camera'], [0, 0, 1])
                    self.assertEqual(point[:2], [0, 0])
                    self.assertEqual(clip([point]*3), [point]*3)
                    self.assertFalse(clip([project(scene['camera'], [0, 0, -1])]*3))
                else:
                    with self.assertRaisesRegex(ValueError, 'outside profile'):
                        load(folder)
                path.write_bytes(bytes(52))
                with self.assertRaisesRegex(ValueError, 'digest'):
                    load(folder)
