# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import sys
import unittest

SUITE = Path(__file__).resolve().parents[2] / 'roundtrip'
FAULTY = Path(__file__).resolve().parent / 'roundtrip_adapters/faulty.py'
sys.path.insert(0, str(SUITE))
from check import CheckFailed, check, invoke, normalize, parse_json

REFERENCE = [sys.executable, str(SUITE / 'reference.py')]
PROFILES = json.loads((SUITE / 'profiles.json').read_text())


def report(command):
    try:
        return check(command)
    except CheckFailed as failed:
        return failed.report


def faulty(mode):
    return [sys.executable, str(FAULTY), mode]


def statuses(rows, outcome):
    return {dialect: row[outcome]['status'] for dialect, row in rows.items()}


class NativeRoundTrip(unittest.TestCase):
    def test_observation_value_identity(self):
        for ambiguous in ('{"op":0,"op":1}', '[NaN]'):
            with self.assertRaises(ValueError):
                parse_json(ambiguous)
        value = lambda text: normalize(parse_json(text))
        self.assertEqual(value('[1]'), value('[1.0]'))
        self.assertNotEqual(value('[false]'), value('[0]'))
        self.assertNotEqual(value('1'), value('1.00000000000000001'))

    def test_reference_adapter(self):
        rows = check(REFERENCE)
        self.assertEqual(set(rows), set(PROFILES))
        for outcome in ('source-recovery', 'reject-rather-than-drop'):
            self.assertEqual(set(statuses(rows, outcome).values()), {'pass'})
        # Document reads are not interpretation evidence.
        self.assertEqual(set(statuses(rows, 'interpretation').values()), {'self-reported'})

    def test_every_profile_has_native_reject_vector(self):
        for dialect, profile in PROFILES.items():
            with self.subTest(dialect=dialect):
                self.assertTrue(profile['reject'])
                for vector in profile['reject']:
                    data = (SUITE / 'fixtures' / vector['fixture']).read_bytes()
                    self.assertIn(vector['token'], json.dumps(json.loads(data)))
                    self.assertNotEqual(data, (SUITE / 'fixtures' / profile['fixture']).read_bytes())

    def test_dropping_adapter_fails_reject(self):
        rows = report(faulty('drop'))
        # The dropper round-trips ordinary fixtures, so only the native
        # reject vectors can expose it.
        self.assertEqual(set(statuses(rows, 'source-recovery').values()), {'pass'})
        for dialect, row in rows.items():
            with self.subTest(dialect=dialect):
                result = row['reject-rather-than-drop']
                self.assertEqual(result['status'], 'fail')
                self.assertIn('exported without', result['detail'])

    def test_accepting_adapter_fails_reject(self):
        rows = report(faulty('passthru'))
        for dialect, row in rows.items():
            with self.subTest(dialect=dialect):
                self.assertEqual(row['reject-rather-than-drop']['status'], 'fail')
                self.assertIn('accepted unrecognised', row['reject-rather-than-drop']['detail'])

    def test_remembered_observations_fail_interpretation(self):
        rows = report(faulty('constant'))
        self.assertEqual(set(statuses(rows, 'source-recovery').values()), {'pass'})
        # Declaring an interpreter does not qualify constant answers.
        self.assertEqual(set(statuses(rows, 'interpretation').values()), {'fail'})

    def test_undeclared_observations_are_self_reported(self):
        rows = report(faulty('raw'))
        self.assertEqual(set(statuses(rows, 'source-recovery').values()), {'pass'})
        self.assertEqual(set(statuses(rows, 'interpretation').values()), {'self-reported'})

    def test_declared_evidence_qualifies_interpretation(self):
        rows = report(faulty('attested'))
        for row in rows.values():
            self.assertEqual(row['interpretation']['status'], 'qualified')
            self.assertEqual(row['interpretation']['evidence']['kind'], 'validator')

    def test_unknown_reference_ir_term_cannot_be_discarded(self):
        # SDK reference encoding only; external adapters use the native vectors.
        for dialect, profile in PROFILES.items():
            with self.subTest(dialect=dialect):
                source = (SUITE / 'fixtures' / profile['fixture']).read_bytes()
                state = json.loads(invoke(REFERENCE, 'import', dialect, source))
                state['root']['args'].append({'op': 'future:required-obligation', 'args': []})
                invoke(REFERENCE, 'export', dialect, json.dumps(state).encode(), reject=True)
