# SPDX-License-Identifier: MIT
import json
import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker, ValidationError


ROOT = Path(__file__).resolve().parents[3]
SCHEMA = ROOT / 'spec/schemas/core/network-flow-evidence-draft.schema.json'
GOLDEN = ROOT / 'conformance/golden/network-flow-evidence-draft.json'


def check_record(record, validator):
    validator.validate(record)
    inventory = record['inventory']
    age = (
        datetime.fromisoformat(record['evaluated_at'].replace('Z', '+00:00'))
        - datetime.fromisoformat(inventory['observed_at'].replace('Z', '+00:00'))
    ).total_seconds()
    fresh = 0 <= age <= inventory['max_age_seconds']
    seen = set()
    for result in record['results']:
        operation = result['operation']
        if operation in seen:
            raise ValueError('duplicate result for operation')
        seen.add(operation)
        if any(residual['requirement'] != operation for residual in result['residuals']):
            raise ValueError('residual names a different operation')
        finding = result['finding']
        if record['replay'] is None:
            if (finding['coverage'] != 'unknown' or finding['basis'] is not None
                    or result['selector'] is not None):
                raise ValueError('inventory-only evidence cannot carry a replay claim')
            continue
        if finding['basis'] != 'synthetic-inference':
            raise ValueError('replay results must identify their synthetic basis')
        if inventory['status'] == 'unavailable':
            if finding['coverage'] != 'unknown':
                raise ValueError('unavailable inventory requires unknown coverage')
        elif inventory['status'] == 'partial' or not fresh:
            # An unknown vector/binding can take precedence over incomplete inventory.
            if finding['coverage'] == 'complete':
                raise ValueError('complete coverage requires fresh, complete inventory')


class NetworkFlowEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema = json.loads(SCHEMA.read_text())
        Draft202012Validator.check_schema(schema)
        cls.validator = Draft202012Validator(schema, format_checker=FormatChecker())
        cls.records = {case['id']: case['record'] for case in json.loads(GOLDEN.read_text())['cases']}

    def test_golden_records_and_shared_provider_outcomes(self):
        for case, record in self.records.items():
            with self.subTest(case=case):
                check_record(record, self.validator)
        linux = self.records['linux-replay']
        routeros = self.records['routeros-replay']
        self.assertEqual(linux['scope'], 'fixture:n3:linux')
        self.assertEqual(routeros['scope'], 'fixture:n3:routeros')
        self.assertEqual(linux['results'], routeros['results'])
        self.assertEqual({r['operation']: (r['finding']['verdict'], r['finding']['policy_decision'])
                          for r in linux['results']},
                         {'display-flow': ('permitted', 'rule:0'),
                          'management-isolation': ('denied', 'default')})
        for case, coverage in [('linux-stale-replay', 'partial'), ('routeros-inventory-only', 'unknown')]:
            self.assertEqual(self.records[case]['results'][0]['finding']['coverage'], coverage)

    def test_schema_rejects_contradictory_or_unexercised_results(self):
        for field, value in [('coverage', 'unknown'), ('basis', 'verified'),
                             ('verdict', 'indeterminate'), ('policy_decision', None)]:
            with self.subTest(field=field):
                record = deepcopy(self.records['linux-replay'])
                record['results'][0]['finding'][field] = value
                with self.assertRaises(ValidationError):
                    check_record(record, self.validator)
        record = deepcopy(self.records['linux-stale-replay'])
        record['results'][0]['residuals'].clear()
        with self.assertRaises(ValidationError):
            check_record(record, self.validator)
        record = deepcopy(self.records['linux-replay'])
        record['evaluated_at'] = '2026-01-01T00:00:00'
        with self.assertRaises(ValidationError):
            check_record(record, self.validator)

    def test_semantic_checks_reject_inconsistent_evidence(self):
        for evaluated_at in ('2026-01-01T00:01:01Z', '2025-12-31T23:59:59Z'):
            with self.subTest(evaluated_at=evaluated_at):
                record = deepcopy(self.records['linux-replay'])
                record['evaluated_at'] = evaluated_at
                with self.assertRaisesRegex(ValueError, 'fresh, complete inventory'):
                    check_record(record, self.validator)
        record = deepcopy(self.records['linux-replay'])
        record['replay'] = None
        with self.assertRaisesRegex(ValueError, 'inventory-only'):
            check_record(record, self.validator)
        record = deepcopy(self.records['linux-stale-replay'])
        record['inventory']['status'] = 'unavailable'
        with self.assertRaisesRegex(ValueError, 'unavailable inventory'):
            check_record(record, self.validator)
        record = deepcopy(self.records['linux-stale-replay'])
        record['results'][0]['residuals'][0]['requirement'] = 'management-isolation'
        with self.assertRaisesRegex(ValueError, 'different operation'):
            check_record(record, self.validator)
        record = deepcopy(self.records['routeros-replay'])
        record['results'][1] = record['results'][0]
        with self.assertRaisesRegex(ValueError, 'duplicate result'):
            check_record(record, self.validator)


if __name__ == '__main__':
    unittest.main()
