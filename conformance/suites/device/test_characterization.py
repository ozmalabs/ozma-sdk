# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / 'examples/device-characterization'
SCHEMA = ROOT / 'spec/schemas/device/characterization-v1.schema.json'


class Characterization(unittest.TestCase):
    check = Draft202012Validator(json.loads(SCHEMA.read_text()))

    def test_examples(self):
        for path in EXAMPLES.glob('*.json'):
            with self.subTest(path=path):
                self.check.validate(json.loads(path.read_text()))

    def test_geometry(self):
        doc = json.loads((EXAMPLES / 'generic-crt.json').read_text())
        for value in [dict(formation='scanned-beam', columns=640),
                      dict(formation='scanned-beam', maskPitchMm=0),
                      dict(formation='fixed-matrix', columns=1920)]:
            with self.subTest(value=value):
                doc['claims'][0]['value'] = value
                self.assertFalse(self.check.is_valid(doc))

    def test_transducer_claim_requires_operating_point(self):
        for filename, condition in [('speaker.json', 'distanceM'), ('actuator.json', 'opposingLoadN')]:
            with self.subTest(filename=filename):
                doc = json.loads((EXAMPLES / filename).read_text())
                del doc['claims'][0]['conditions'][condition]
                self.assertFalse(self.check.is_valid(doc))

    def test_projected_screen_response(self):
        doc = json.loads((EXAMPLES / 'projector.json').read_text())
        claims = doc['claims']
        def presentation_style(context):
            matching = [claim['value'] for claim in claims if claim['conditions'] == context]
            return 'labelled outlines' if len(matching) == 1 and matching[0] < 10 else 'baseline'

        setup = dict(screen='hall-matte', setup='hall-calibration/3', preset='cinema')
        self.assertEqual(presentation_style(setup | {'ambientScreenLux': 90}), 'labelled outlines')
        self.assertEqual(presentation_style(setup | {'ambientScreenLux': 2}), 'baseline')
        self.assertEqual(presentation_style(setup), 'baseline')
        self.assertEqual(presentation_style(setup | {'ambientScreenLux': 45}), 'baseline')
        del claims[0]['conditions']['ambientScreenLux']
        self.assertFalse(self.check.is_valid(doc))

    def test_conditional_lanes(self):
        doc = json.loads((EXAMPLES / 'motherboard.json').read_text())
        widths = {claim['conditions']['slotOccupancy']['M2_1']: claim['value']
                  for claim in doc['claims']}
        self.assertEqual(widths, {False: 16, True: 8})
        claim = doc['claims'][0]
        claim['conditions']['slotOccupancy']['M2_1'] = 'false'
        self.assertFalse(self.check.is_valid(doc))
        del claim['conditions']['slotOccupancy']
        claim['value'] = -1
        self.assertFalse(self.check.is_valid(doc))
