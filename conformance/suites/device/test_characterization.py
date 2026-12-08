# SPDX-License-Identifier: MIT
import json
import subprocess
import sys
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / 'examples/device-characterization'
SCHEMA = ROOT / 'spec/schemas/device/characterization-v1.schema.json'


class Characterization(unittest.TestCase):
    check = Draft202012Validator(json.loads(SCHEMA.read_text()))

    def assert_schema_error(self, value, keyword, path, message=None):
        errors = list(self.check.iter_errors(value))
        self.assertTrue(any(error.validator == keyword and list(error.path) == path
                            and (message is None or message in error.message)
                            for error in errors), errors)

    def test_examples(self):
        for path in EXAMPLES.glob('*.json'):
            with self.subTest(path=path):
                self.check.validate(json.loads(path.read_text()))

    def test_unidentified_unit_preserves_foreign_evidence(self):
        source = (EXAMPLES / 'unidentified-unit.json').read_bytes()
        doc = json.loads(source)
        self.check.validate(doc)
        adapter = ROOT / 'conformance/roundtrip/reference.py'
        def invoke(operation, data):
            return subprocess.run([sys.executable, str(adapter), operation, 'device-characterization/1'],
                                  input=data, capture_output=True, check=True).stdout
        self.assertEqual(invoke('export', invoke('import', source)), source)
        del doc['subject']['unit']
        self.assert_schema_error(doc, 'required', ['subject'], "'unit'")
        doc['subject']['scope'] = 'model'
        self.assert_schema_error(doc, 'required', ['subject'], "'manufacturer'")

    def test_geometry(self):
        doc = json.loads((EXAMPLES / 'generic-crt.json').read_text())
        for value in [dict(formation='scanned-beam', columns=640),
                      dict(formation='scanned-beam', maskPitchMm=0),
                      dict(formation='fixed-matrix', columns=1920)]:
            with self.subTest(value=value):
                doc['claims'][0]['value'] = value
                self.assert_schema_error(doc, 'oneOf', ['claims', 0, 'value'])

    def test_transducer_claim_requires_operating_point(self):
        for filename, condition in [('speaker.json', 'distanceM'), ('actuator.json', 'opposingLoadN')]:
            with self.subTest(filename=filename):
                doc = json.loads((EXAMPLES / filename).read_text())
                del doc['claims'][0]['conditions'][condition]
                self.assert_schema_error(doc, 'required', ['claims', 0, 'conditions'], condition)

    def test_projected_screen_response(self):
        doc = json.loads((EXAMPLES / 'projector.json').read_text())
        claims = doc['claims']
        def presentation_style(context, evidence=None):
            required = ('authorized', 'fresh', 'screen_plane')
            if not evidence or not all(evidence.get(key) is True for key in required):
                return 'baseline'
            measurements = {(claim['evidence']['method'], claim['value']) for claim in claims
                            if claim['property'] == 'projection.on-screen-contrast'
                            and claim['evidence']['kind'] in {'review-measurement', 'observation'}
                            and all(key in context and context[key] == value
                                    for key, value in claim['conditions'].items())}
            if len(measurements) == 1:
                _, contrast = measurements.pop()
                if contrast < 10:
                    return 'labelled outlines'
            return 'baseline'

        verified = dict(authorized=True, fresh=True, screen_plane=True)
        setup = dict(screen='hall-matte', setup='hall-calibration/3', preset='cinema')
        bright = setup | {'ambientScreenLux': 90, 'sensorId': 'east'}
        self.assertEqual(presentation_style(bright), 'baseline')
        self.assertEqual(presentation_style(bright, verified), 'labelled outlines')
        for flag in verified:
            self.assertEqual(presentation_style(bright, verified | {flag: False}), 'baseline')
            self.assertEqual(presentation_style(bright, {k:v for k,v in verified.items() if k != flag}), 'baseline')
        for context in [setup, setup | {'ambientScreenLux': 2}, setup | {'ambientScreenLux': 45}]:
            self.assertEqual(presentation_style(context, verified), 'baseline')
        claims.append(claims[1] | {'property': 'example.unrelated'})
        claims.append(claims[1] | {'evidence': claims[1]['evidence'] | {'source':'second survey'}})
        self.assertEqual(presentation_style(bright, verified), 'labelled outlines')
        for conflicting in [{'value': 15}, {'evidence': claims[1]['evidence'] | {'method':'checkerboard'}}]:
            claims.append(claims[1] | conflicting)
            self.assertEqual(presentation_style(bright, verified), 'baseline')
            claims.pop()
        claims[:] = [claims[1] | {'evidence': claims[1]['evidence'] | {'kind':'example.lab/simulation'}}]
        self.assertEqual(presentation_style(bright, verified), 'baseline')
        del claims[0]['conditions']['ambientScreenLux']
        self.assert_schema_error(doc, 'required', ['claims', 0, 'conditions'], 'ambientScreenLux')

    def test_conditional_lanes(self):
        doc = json.loads((EXAMPLES / 'motherboard.json').read_text())
        widths = {claim['conditions']['slotOccupancy']['M2_1']: claim['value']
                  for claim in doc['claims']}
        self.assertEqual(widths, {False: 16, True: 8})
        claim = doc['claims'][0]
        claim['conditions']['slotOccupancy']['M2_1'] = 'false'
        self.assert_schema_error(doc, 'type', ['claims', 0, 'conditions', 'slotOccupancy', 'M2_1'])
        del claim['conditions']['slotOccupancy']
        claim['value'] = -1
        self.assert_schema_error(doc, 'minimum', ['claims', 0, 'value'])
