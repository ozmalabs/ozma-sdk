# SPDX-License-Identifier: MIT
"""Cross-profile negative paths. Trusted inputs, not a production grant issuer."""
import json
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from storage_reference import Collection, Refused
if __package__:
    from .test_scoped_access import read_fixture
else:
    from test_scoped_access import read_fixture


def golden(name):
    return json.loads((ROOT / 'conformance/golden' / (name + '.json')).read_text())


class AuthorityBoundaries(unittest.TestCase):
    def test_release(self):
        validator = Draft202012Validator(json.loads(
            (ROOT / 'spec/schemas/core/scoped-access-v1.schema.json').read_text()))
        for case in golden('authority-boundaries')['read']:
            with self.subTest(case=case['id']):
                principal, binding, control, request, decision, *_ = golden('scoped-access-read')
                if 'sessionMesh' in case:
                    principal['session']['mesh'] = case['sessionMesh']
                if 'bindingStatus' in case:
                    binding['status'] = case['bindingStatus']
                if 'effect' in case:
                    control['effect'] = case['effect']
                for record in (principal, binding, control, request, decision):
                    validator.validate(record)
                result = read_fixture(principal, binding, control, request, decision, {'A': b'original'}, case['at'])
                expected = {'bytes': b'original'} if case['outcome'] == 'observed' else {'status': case['outcome']}
                self.assertEqual(result, expected)

    def test_receipt(self):
        for case in golden('authority-boundaries')['receipt']:
            with self.subTest(case=case['id']):
                owner = ('home', 'alice', 'first')
                caller = ('home', 'alice', case['instance'])
                def authorize(subject, operation, item):
                    return subject == owner and (operation != 'lookup' or not case.get('revoked'))
                store = Collection(authorize, lambda _: 'policy-1')
                receipt = store.commit(owner, 'request-1', 'document', None, b'initial')
                if case['outcome'] == 'committed':
                    self.assertEqual(store.receipt(caller, 'request-1'), receipt)
                else:
                    for key in ('request-1', 'missing'):
                        with self.assertRaisesRegex(Refused, '^denied$'):
                            store.receipt(caller, key)
