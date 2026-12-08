# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[3]


def validator(name, component=None):
    schema = json.loads((ROOT / f'spec/schemas/device/{name}-v1.schema.json').read_text())
    if component:
        schema = dict(schema[component], **{'$defs': schema['$defs']})
    return Draft202012Validator(schema)


def golden(name):
    return json.loads((ROOT / f'conformance/golden/device-{name}-v1.json').read_text())


class FirmwareVectors(unittest.TestCase):
    def test_provenance_device_spec(self):
        validator('ir').validate(golden('firmware-provenance'))

    def test_manifest_shape_and_target(self):
        manifest_schema = validator('firmware-manifest')
        for case in golden('firmware-manifest')['cases']:
            with self.subTest(case=case['id']):
                manifest = case['manifest']
                manifest_schema.validate(manifest)
                # Equality between distant fields is a Core admission requirement.
                self.assertEqual(manifest['target'] == manifest['hal']['target'], case['expected'] == 'accept')
                missing = copy.deepcopy(manifest)
                del missing['hal']
                errors = list(manifest_schema.iter_errors(missing))
                self.assertTrue(any(e.validator == 'required' and list(e.path) == [] for e in errors), errors)

    def test_hal_requests_and_results(self):
        hal_schema = validator('device-hal-request')
        for case in golden('hal-request')['cases']:
            with self.subTest(case=case['id']):
                request = case['request']
                if case['expected'] == 'accept':
                    hal_schema.validate(request)
                    hal_schema.validate(case['result'])
                else:
                    nested = list(hal_schema.iter_errors(request))[0].context
                    if case['id'] == 'capability-operation-mismatch':
                        self.assertTrue(any(e.validator == 'const' and list(e.path) == ['capability']
                                            for e in nested), nested)
                    else:
                        self.assertTrue(any(e.validator == 'oneOf' and list(e.path) == ['operation']
                                            for e in nested), nested)

    def test_can_payload_lengths_and_brs(self):
        hal_schema = validator('device-hal-request')
        request = next(c['request'] for c in golden('hal-request')['cases'] if c['id'] == 'can-fd-send')
        send = request['operation']
        for change in ({'data': [0] * 13}, {'fd': False, 'data': [0] * 9},
                       {'fd': False, 'brs': True, 'data': []}, {'identifier': 1 << 40}):
            with self.subTest(change=change):
                errors = list(hal_schema.iter_errors(request | {'operation': send | change}))
                self.assertTrue(any(list(e.path) == ['operation'] for e in errors[0].context), errors)
