# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[3]


def identity(record):
    return record['source'], record.get('source_id') or record['name']


def uninstalled(previous, current):
    """Titles a consumer may report removed: only from sources observed in `current`."""
    observed = {s['source'] for s in current.get('sources', []) if s.get('observed')}
    now = {identity(r) for r in current['records']}
    return {identity(r) for r in previous['records']
            if r['source'] in observed and identity(r) not in now}


class SoftwareInventory(unittest.TestCase):
    def setUp(self):
        schema = json.loads((ROOT / 'spec/schemas/core/software-inventory-v1.schema.json').read_text())
        Draft202012Validator.check_schema(schema)
        self.check = Draft202012Validator(schema)
        self.doc = json.loads((ROOT / 'conformance/golden/software-inventory.json').read_text())
        self.check.validate(self.doc)

    def test_runtime_shape_validates(self):
        # Shape asserted by the runtime's record_serializes_controller_shape and
        # inventory payload tests: defaults are present, enums are snake_case.
        minimal = {'records': [{'name': 'Half-Life', 'source': 'steam', 'source_id': '', 'scope': 'unknown',
                                'update_state': 'unknown', 'identifiers': {'steam_appid': '70'},
                                'metadata': {'buildid': '123'}}], 'reported_at': 42.5}
        self.check.validate(minimal)

    def test_unknown_values_are_refused_not_coerced(self):
        for path, value, keyword in [(('records', 0, 'scope'), 'machine', 'enum'),
                                     (('records', 0, 'update_state'), 'up_to_date', 'enum'),
                                     (('records', 0, 'source'), 'Microsoft Store', 'pattern'),
                                     (('records', 0, 'identifiers', 'steam_appid'), 70, 'type')]:
            doc = copy.deepcopy(self.doc)
            target = doc
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path):
                self.assertEqual([(e.validator, tuple(e.path)) for e in self.check.iter_errors(doc)],
                                 [(keyword, path)])
        doc = copy.deepcopy(self.doc)
        doc['records'][0]['future_field'] = 1
        self.assertEqual([(e.validator, list(e.path)) for e in self.check.iter_errors(doc)],
                         [('additionalProperties', ['records', 0])])
        doc = self.doc | {'future_field': 1}
        self.assertEqual([(e.validator, list(e.path)) for e in self.check.iter_errors(doc)],
                         [('additionalProperties', [])])

    def test_external_only_sources_cannot_mutate(self):
        doc = copy.deepcopy(self.doc)
        doc['sources'][0]['operations'].append('update')
        self.assertFalse(self.check.is_valid(doc))
        doc['sources'][0]['external_only'] = False
        self.check.validate(doc)

    def test_identity_uses_source_and_native_id(self):
        ids = [identity(r) for r in self.doc['records']]
        self.assertIn(('steam', '70'), ids)
        self.assertIn(('microsoft_store', 'Example.Notes_8wekyb3d8bbwe'), ids)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(identity({'source': 'brew', 'source_id': '', 'name': 'jq'}), ('brew', 'jq'))

    def test_missing_source_is_not_uninstall(self):
        previous = self.doc
        current = copy.deepcopy(previous)
        current['records'] = [r for r in current['records'] if r['source'] not in ('steam', 'dpkg')]
        # Steam was observed and reported nothing for AppID 70; dpkg was not observed.
        self.assertEqual(uninstalled(previous, current), {('steam', '70')})
        current['sources'][0]['observed'] = False
        self.assertEqual(uninstalled(previous, current), set())
