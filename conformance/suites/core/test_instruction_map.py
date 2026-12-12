# SPDX-License-Identifier: MIT
"""Draft instruction map schema: vectors, and agreement with Ozagia's validator and corpus.

The vectors run everywhere. With OZAGIA_ROOT set to an Ozagia checkout, the suite also runs
Ozagia's validator (``src/ozagia/core/instruction_map.py``, standard library only, loaded by
path) on every vector, every brief's gold map and every L2 compile target, and compares.
"""
import copy
import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource


ROOT = Path(__file__).resolve().parents[3]
SCHEMA = ROOT / 'spec/schemas/core/instruction-map-draft.schema.json'
GOLDEN = ROOT / 'conformance/golden/instruction-map-draft.json'


def validators():
    schema = json.loads(SCHEMA.read_text())
    Draft202012Validator.check_schema(schema)
    registry = Registry().with_resource(schema['$id'], Resource.from_contents(schema))
    proposal = {'$ref': schema['$id'] + '#/$defs/proposal'}
    return {'strict': Draft202012Validator(schema),
            'proposal': Draft202012Validator(proposal, registry=registry)}


def apply_patch(base, patch):
    doc = copy.deepcopy(base)
    for step in patch:
        path = step['path']
        value = step['repeat'] * step['count'] if 'repeat' in step else step.get('value')
        if not path:
            doc = value
            continue
        parent = doc
        for key in path[:-1]:
            parent = parent[key]
        if step['op'] == 'delete':
            del parent[path[-1]]
        else:
            parent[path[-1]] = value
    return doc


def load_ozagia(root):
    path = Path(root) / 'src/ozagia/core/instruction_map.py'
    spec = importlib.util.spec_from_file_location('ozagia_instruction_map', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ozagia_corpus(root):
    """(name, map, mode) for each gold brief map and each L2 compile target."""
    root = Path(root)
    for path in sorted((root / 'evaluation/instruction_ir/briefs').glob('*/gold_ir.json')):
        yield f'brief {path.parent.name}', json.loads(path.read_text()), 'strict'
    for path in sorted((root / 'evaluation/instruction_ir/l2/data').glob('*.jsonl')):
        for line in path.read_text().splitlines():
            row = json.loads(line)
            if row['task'] != 'compile':
                continue
            target = json.loads(row['messages'][-1]['content'])
            yield f'{path.name} {row["id"]}', target, 'proposal' if row.get('negative') else 'strict'


class InstructionMapSchema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.validators = validators()
        cls.golden = json.loads(GOLDEN.read_text())

    def test_vectors(self):
        for case in self.golden['cases']:
            doc = apply_patch(self.golden['base'], case['patch'])
            for mode, validator in self.validators.items():
                with self.subTest(case=case['id'], mode=mode):
                    self.assertEqual(validator.is_valid(doc), case[mode])

    def test_strict_implies_proposal(self):
        for case in self.golden['cases']:
            if case['strict']:
                self.assertTrue(case['proposal'], case['id'])


@unittest.skipUnless(os.environ.get('OZAGIA_ROOT'), 'set OZAGIA_ROOT to compare with Ozagia')
class OzagiaAgreement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.validators = validators()
        cls.golden = json.loads(GOLDEN.read_text())
        cls.ozagia = load_ozagia(os.environ['OZAGIA_ROOT'])

    def test_schema_marker(self):
        schema = json.loads(SCHEMA.read_text())
        self.assertEqual(schema['$defs']['proposal']['properties']['schema']['const'], self.ozagia.SCHEMA)
        self.assertEqual(schema['$defs']['proposal']['required'], list(self.ozagia.TOP_KEYS))

    def test_vectors_against_ozagia(self):
        for case in self.golden['cases']:
            doc = apply_patch(self.golden['base'], case['patch'])
            expected = case.get('ozagia', case)
            for mode in ('strict', 'proposal'):
                with self.subTest(case=case['id'], mode=mode):
                    errors = self.ozagia.validate(doc, mode)
                    self.assertEqual(not errors, expected[mode], errors)

    def test_corpus(self):
        counts = {}
        differences = []
        for name, doc, mode in ozagia_corpus(os.environ['OZAGIA_ROOT']):
            key = name.split()[0] + ' ' + mode
            counts[key] = counts.get(key, 0) + 1
            for check in ('strict', 'proposal'):
                ozagia = not self.ozagia.validate(doc, check)
                schema = self.validators[check].is_valid(doc)
                if ozagia != schema:
                    differences.append(f'{name} {check}: ozagia={ozagia} schema={schema}')
            # A strict target passes both modes; a proposal target passes proposal mode only.
            if self.ozagia.validate(doc, mode) or (
                    mode == 'proposal' and not self.ozagia.validate(doc, 'strict')):
                differences.append(f'{name}: not a {mode}-only map for Ozagia')
        print('instruction map corpus:', json.dumps(counts, sort_keys=True), file=sys.stderr)
        self.assertGreater(counts.get('brief strict', 0), 0)
        self.assertGreater(counts.get('train.jsonl proposal', 0), 0)
        self.assertEqual(differences, [])


if __name__ == '__main__':
    unittest.main()
