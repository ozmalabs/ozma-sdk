# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import unittest
from jsonschema import Draft202012Validator

SCHEMAS = Path(__file__).resolve().parents[3] / 'spec/schemas'


def validator(name, fragment=None):
    schema = json.loads((SCHEMAS / name).read_text())
    if fragment:
        schema = {'$defs': schema['$defs'], '$ref': '#/$defs/' + fragment}
    return Draft202012Validator(schema)


class ConditionalShapes(unittest.TestCase):
    def test_partial_import(self):
        check = validator('device/partial-import-v1.schema.json')
        for fmt, device, valid in [
            ('CMSIS-SVD', {'name': 'STM32F0', 'peripherals': []}, True),
            ('CMSIS-SVD', {'name': 'STM32F0', 'peripherals': [{}]}, False),
            ('DBC', {'frames': []}, True),
        ]:
            doc = dict(format='ozma-device-partial-import', format_version=1, status='partial',
                       source=dict(format=fmt, locator='fixture'), device=device, semantic_loss=[],
                       completeness=dict(executable=False, imported=[], required_for_execution=['review']))
            with self.subTest(fmt=fmt, device=device):
                self.assertEqual(check.is_valid(doc), valid)

    def test_behaviour_trace_discriminator(self):
        check = validator('device/partial-import-v1.schema.json')
        path = SCHEMAS.parents[1] / 'conformance/golden/device-behaviour-trace-partial-v1.json'
        trace = json.loads(path.read_text())
        self.assertTrue(check.is_valid(trace))
        errors = [(error.validator, list(error.path), error.message)
                  for error in check.iter_errors(trace | {'device': {'frames': []}})]
        self.assertIn(('required', ['device'], "'bindings' is a required property"), errors)

    def test_asset_sandbox(self):
        for shape, kind in [('FontAssetRef', 'font'), ('AssetRef', 'image')]:
            asset = dict(id='a', path='a', mime='application/octet-stream', sha256='0'*64, kind=kind)
            check = validator('display/ir-v1.schema.json', shape)
            for extra, valid in [({}, True), ({'executable': False}, True), ({'executable': True}, False),
                                 ({'executable': True, 'sandbox': 'none'}, False),
                                 ({'executable': True, 'sandbox': 'wasm'}, True)]:
                with self.subTest(shape=shape, extra=extra):
                    self.assertEqual(check.is_valid(asset | extra), valid)

    def test_transition(self):
        check = validator('device/ir-v1.schema.json', 'firmware_transition')
        edge = {'from': 'old', 'to': 'new', 'notes': []}
        for fields, valid in [({'status':'unknown'}, True), ({'status':'supported'}, False),
                              ({'status':'supported', 'method':'flash'}, True),
                              ({'status':'blocked'}, False), ({'status':'blocked','notes':['  ']}, False),
                              ({'status':'blocked','notes':['No updater']}, True)]:
            with self.subTest(fields=fields):
                self.assertEqual(check.is_valid(edge | fields), valid)
