# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

SUITE = Path(__file__).resolve().parents[2] / 'roundtrip'
FAULTY = Path(__file__).resolve().parent / 'roundtrip_adapters/faulty.py'
sys.path.insert(0, str(SUITE))
from check import CheckFailed, check, invoke, normalize, parse_json, pointer_value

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


class AdapterOutcomes(unittest.TestCase):
    """Exercise the checker with synthetic replies at the adapter boundary."""

    def run_profile(self, *, refuse='export', code=2, output=b'', evidence=b''):
        dialect = 'widget-ir/1'
        profile = parse_json((SUITE / 'profiles.json').read_bytes())[dialect]
        fixtures = SUITE / 'fixtures'
        source = (fixtures / profile['fixture']).read_bytes()
        probe = (fixtures / profile['probe']['fixture']).read_bytes()
        negative = (fixtures / profile['reject'][0]['fixture']).read_bytes()
        # Export and observe must receive the imported state, not native bytes.
        stages = {
            'import': ('import', dialect, negative),
            'export': ('export', dialect, b'negative-ir'),
            'cross': ('export', 'example.unsupported/' + dialect, b'main-ir'),
        }
        replies = {
            ('import', dialect, source): (0, b'main-ir'),
            ('export', dialect, b'main-ir'): (0, source),
            ('observe', dialect, b'main-ir'): (0, source),
            ('import', dialect, probe): (0, b'probe-ir'),
            ('observe', dialect, b'probe-ir'): (0, probe),
            ('evidence', dialect, b''): (0, evidence),
            stages['import']: (0, b'negative-ir'),
            stages['export']: (2, b''),
            stages['cross']: (2, b''),
        }
        replies[stages[refuse]] = (code, output)

        def respond(command, op, target, data):
            status, stdout = replies[op, target, data]
            return subprocess.CompletedProcess(command, status, stdout, b'diagnostic')

        with patch('check.run', side_effect=respond):
            try:
                return check(['synthetic'], {dialect: profile})[dialect]
            except CheckFailed as failure:
                return failure.report[dialect]

    def test_refusal_requires_status_two_and_empty_stdout(self):
        for stage in ('import', 'export', 'cross'):
            for code, output, expected in ((2, b'', 'pass'), (2, b'partial', 'fail'), (1, b'', 'fail')):
                with self.subTest(stage=stage, code=code, output=output):
                    row = self.run_profile(refuse=stage, code=code, output=output)
                    self.assertEqual(row['source-recovery']['status'], 'pass')
                    self.assertEqual(row['interpretation']['status'], 'self-reported')
                    self.assertEqual(row['reject-rather-than-drop']['status'], expected)

    def test_invalid_declaration_fails_only_interpretation(self):
        for evidence in (b'{', b'{"kind":"interpreter"}', b'{"kind":"renderer","name":""}',
                         b'{"kind":"unknown","name":"fixture"}'):
            with self.subTest(evidence=evidence):
                row = self.run_profile(evidence=evidence)
                self.assertEqual(row['source-recovery']['status'], 'pass')
                self.assertEqual(row['interpretation']['status'], 'fail')
                self.assertEqual(row['reject-rather-than-drop']['status'], 'pass')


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
                    shown = data.decode() if profile.get('codec') == 'text' else json.dumps(json.loads(data))
                    self.assertIn(vector['token'], shown)
                    self.assertNotEqual(data, (SUITE / 'fixtures' / profile['fixture']).read_bytes())

    def test_reject_vectors_differ_only_at_construct(self):
        def paths(a, b, at=''):
            if type(a) is not type(b) or not isinstance(a, (dict, list)):
                return [] if normalize(a) == normalize(b) else [at]
            if isinstance(a, list) and len(a) != len(b):
                return [at]
            keys = set(a) | set(b) if isinstance(a, dict) else range(len(a))
            out = []
            for k in keys:
                child = at + '/' + str(k).replace('~', '~0').replace('/', '~1')
                if isinstance(a, dict) and (k not in a or k not in b):
                    out.append(child)
                else:
                    out += paths(a[k], b[k], child)
            return out

        for dialect, profile in PROFILES.items():
            if profile.get('codec') == 'text':
                # Line-oriented native formats: exactly one line differs, at `construct`.
                base = (SUITE / 'fixtures' / profile['fixture']).read_text().splitlines()
                for vector in profile['reject']:
                    with self.subTest(dialect=dialect, fixture=vector['fixture']):
                        data = (SUITE / 'fixtures' / vector['fixture']).read_text().splitlines()
                        number = int(vector['construct'].removeprefix('line '))
                        self.assertEqual(data[:number - 1] + data[number:], base)
                        self.assertIn(vector['token'], data[number - 1])
                continue
            base = parse_json((SUITE / 'fixtures' / profile['fixture']).read_bytes())
            for vector in profile['reject']:
                with self.subTest(dialect=dialect, fixture=vector['fixture']):
                    data = parse_json((SUITE / 'fixtures' / vector['fixture']).read_bytes())
                    construct = vector['construct']
                    # The token is the unknown member name or lies inside its value.
                    at = json.dumps(pointer_value(json.loads(
                        (SUITE / 'fixtures' / vector['fixture']).read_bytes()), construct))
                    self.assertTrue(vector['token'] == construct.rsplit('/', 1)[1]
                                    or vector['token'] in at)
                    parent, index = construct.rsplit('/', 1)
                    diff = paths(base, data)
                    if diff != [construct]:
                        # Only one element appended at exactly `construct`.
                        self.assertEqual(diff, [parent])
                        self.assertIsInstance(pointer_value(data, parent), list)
                        self.assertEqual(index, str(len(pointer_value(base, parent))))
                        self.assertEqual(len(pointer_value(data, parent)), int(index) + 1)
                        self.assertEqual(normalize(pointer_value(data, parent)[:-1]),
                                         normalize(pointer_value(base, parent)))

    def test_reference_rejects_for_the_construct(self):
        for dialect, profile in PROFILES.items():
            for vector in profile['reject']:
                with self.subTest(dialect=dialect):
                    data = (SUITE / 'fixtures' / vector['fixture']).read_bytes()
                    result = subprocess.run([*REFERENCE, 'import', dialect], input=data,
                                            capture_output=True, timeout=30)
                    self.assertEqual((result.returncode, result.stdout), (2, b''))
                    self.assertIn(vector['token'], result.stderr.decode())

    def test_probe_observations_differ(self):
        for dialect, profile in PROFILES.items():
            with self.subTest(dialect=dialect):
                probe = profile['probe']['observe']
                self.assertTrue(any(normalize(probe.get(k)) != normalize(v)
                                    for k, v in profile['observe'].items()))

    def test_adapter_failures_are_reported(self):
        rows = report(['/nonexistent/ozma-adapter'])
        self.assertEqual(set(rows), set(PROFILES))
        for row in rows.values():
            self.assertEqual({r['status'] for r in row.values()}, {'fail'})
            self.assertIn('could not run', row['source-recovery']['detail'])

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
        # Correct answers for the main fixture plus a declared interpreter are
        # not enough: the probe vector exposes values not derived from the IR.
        for dialect, row in rows.items():
            with self.subTest(dialect=dialect):
                self.assertEqual(row['interpretation']['status'], 'fail')
                self.assertIn('changed observable', row['interpretation']['detail'])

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
