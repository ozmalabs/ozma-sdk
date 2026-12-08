# SPDX-License-Identifier: MIT
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[3]


def read_fixture(principal, binding, control, request, decision, revisions, at):
    """One pinned-read policy under trusted inputs; not a general RBAC engine."""
    target = request['target']
    required = (
        decision['outcome'] == 'admitted',
        decision['session'] == principal['session'],
        decision['subject'] == principal['subject'] == binding['subject'],
        decision['target'] == target,
        target['object'] == control['resourceScope'] == binding['resourceScope'],
        decision['operation'] == control['operation'] == 'object.read',
        control['effect'] == 'grant',
        control['rule'] == {'ref': {'mesh': 'home', 'id': 'reader-may-read'}, 'revision': '1'},
        binding['role'] == {'ref': {'mesh': 'home', 'id': 'reader'}, 'revision': '1'},
        decision['controls'] == [control['control']],
        decision['bindings'] == [binding['binding']],
        binding['status'] == 'active',
        binding['validFrom'] <= at < binding['expiresAt'],
        control['validFrom'] <= at < control['expiresAt'],
        decision['asOf'] <= at < decision['expiresAt'],
        not decision['constraints'] and not decision['duties'],
    )
    if not all(required):
        return {'status': 'denied'}
    if target['revision'] not in revisions:
        return {'status': 'unavailable'}
    return {'bytes': revisions[target['revision']]}


class ScopedAccess(unittest.TestCase):
    def setUp(self):
        schema = json.loads((ROOT / 'spec/schemas/core/scoped-access-v1.schema.json').read_text())
        Draft202012Validator.check_schema(schema)
        self.check = Draft202012Validator(schema)
        self.records = json.loads((ROOT / 'conformance/golden/scoped-access-read.json').read_text())
        for record in self.records:
            self.check.validate(record)

    def test_current_and_pin_are_exclusive(self):
        record = self.records[3]
        target = record['target']
        self.check.validate(record | {'target': {'object': target['object'], 'current': True}})
        errors = self.check.iter_errors(record | {'target': target | {'current': True}})
        nested = [error for outer in errors for error in outer.context]
        self.assertIn(('additionalProperties', ['target'], "Additional properties are not allowed ('current' was unexpected)"),
                      [(error.validator, list(error.absolute_path), error.message) for error in nested])

    def test_enforce_at_release(self):
        principal, binding, control, request, decision, denied, observed = self.records
        self.assertEqual(principal['subject'], binding['subject'])
        self.assertEqual(decision['controls'], [control['control']])
        self.assertEqual(decision['bindings'], [binding['binding']])
        self.assertEqual(request['target'], decision['target'])
        self.assertEqual(decision['outcome'], 'admitted')
        # Two alternative histories of this occurrence. Object B is now current.
        revisions = {'A': b'original', 'B': b'replacement'}
        revoked = binding | {'binding': binding['binding'] | {'revision': '2'}, 'status': 'revoked'}
        for active, expected, permitted in [(binding, observed, True), (revoked, denied, False)]:
            reply = read_fixture(principal, active, control, request, decision, revisions, expected['at'])
            self.assertEqual(expected['decision'], decision['decision'])
            self.assertEqual(expected['point'], decision['stage'])
            self.assertEqual(expected['status'], 'observed' if permitted else 'denied')
            self.assertEqual(reply, {'bytes': b'original'} if permitted else {'status': 'denied'})
        self.assertEqual(read_fixture(principal, binding, control, request, decision,
                                     {'B': b'replacement'}, 12), {'status': 'unavailable'})
        other_role = binding | {'role': binding['role'] | {'revision': '2'}}
        self.assertEqual(read_fixture(principal, other_role, control, request, decision,
                                     revisions, 12), {'status': 'denied'})
