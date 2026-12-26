# SPDX-License-Identifier: MIT
import copy
import hashlib
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_consumer_attestation as attestation
import sdk_consumer_report as report


CONSUMERS = ('studio', 'ozagia', 'ozmaos', 'controller')


def expected_document():
    return {
        'format': report.EXPECTATION_FORMAT,
        'bindings': [
            {'consumer': consumer, 'owner': f'{consumer}-owner',
             'owner_revision': 'owner-r2', 'sdk_revision': 'sdk-r4',
             'consumer_revision': f'{consumer}-r8', 'operation': 'resource-lease.request',
             'direction': 'consumer_to_sdk', 'scope': 'offline:lease',
             'target': f'{consumer}/lease-client', 'artifact_digest': 'a' * 64,
             'expires_at_ms': 101, 'max_age_ms': 50}
            for consumer in CONSUMERS
        ],
    }


def observation_document(consumer, **changes):
    expected = expected_document()['bindings'][CONSUMERS.index(consumer)]
    row = {**expected, 'status': 'observed', 'observed_at_ms': 50,
           'expires_at_ms': 101, 'max_age_ms': 50}
    row.update(changes)
    return {'format': attestation.FORMAT, 'observations': [row]}


class SDKConsumerReport(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.expected_path = self.root / 'expected.json'
        self.expected_raw = json.dumps(expected_document(), separators=(',', ':')).encode()
        self.expected_path.write_bytes(self.expected_raw)

    def observation_file(self, consumer, *, raw=None, **changes):
        path = self.root / f'{consumer}-{len(list(self.root.glob("*.json")))}.json'
        if raw is None:
            raw = json.dumps(observation_document(consumer, **changes), separators=(',', ':')).encode()
        path.write_bytes(raw)
        return path, raw

    def test_multiple_owner_files_compare_and_report_exact_input_digests(self):
        files = [self.observation_file(consumer) for consumer in CONSUMERS]
        result = report.build_report(self.expected_path, [path for path, _ in files], now_ms=100)
        self.assertTrue(result['all_matched'])
        self.assertEqual(result['executed'], False)
        self.assertEqual(result['authority'], 'none; offline comparison only')
        self.assertEqual(result['raw_digests']['expectations'], hashlib.sha256(self.expected_raw).hexdigest())
        digest_by_consumer = {
            consumer: hashlib.sha256(raw).hexdigest()
            for consumer, (_, raw) in zip(CONSUMERS, files, strict=True)
        }
        for row in result['results']:
            self.assertEqual(row['raw_digests'], [digest_by_consumer[row['consumer']]])
        self.assertEqual(len(result['raw_digests']['observation_files']), 4)

    def test_missing_consumer_remains_unknown_and_has_no_synthetic_digest(self):
        path, _ = self.observation_file('studio')
        result = report.build_report(self.expected_path, [path], now_ms=100)
        states = {row['consumer']: row['state'] for row in result['results']}
        self.assertEqual(states, {'studio': 'matched', 'ozagia': 'unknown',
                                  'ozmaos': 'unknown', 'controller': 'unknown'})
        self.assertEqual(result['results'][1]['raw_digests'], [])
        self.assertFalse(result['all_matched'])

    def test_skipped_stale_and_wrong_target_are_visible_with_mismatch_details(self):
        skipped, _ = self.observation_file('studio', status='skipped')
        expired, _ = self.observation_file('ozagia', expires_at_ms=100)
        wrong_target, _ = self.observation_file('ozmaos', target='other/target')
        result = report.build_report(self.expected_path, [skipped, expired, wrong_target], now_ms=100)
        states = {row['consumer']: row for row in result['results']}
        self.assertEqual(states['studio']['state'], 'skipped')
        self.assertEqual(states['ozagia']['state'], 'stale')
        self.assertEqual(states['ozmaos']['state'], 'mismatch')
        self.assertEqual(states['ozmaos']['mismatches'], ['target'])
        self.assertEqual(states['controller']['state'], 'unknown')
        self.assertFalse(result['all_matched'])

    def test_duplicate_keys_in_expectation_or_owner_file_are_rejected(self):
        self.expected_path.write_text(
            '{"format":"org.ozma.sdk-consumer-expectations/1",'
            '"bindings":[],"bindings":[]}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
            report.build_report(self.expected_path, [], now_ms=100)

        self.expected_path.write_bytes(self.expected_raw)
        path, _ = self.observation_file(
            'studio', raw=b'{"format":"org.ozma.sdk-consumer-observations/1",'
            b'"observations":[],"observations":[]}')
        with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
            report.build_report(self.expected_path, [path], now_ms=100)

    def test_duplicate_consumer_across_files_and_duplicate_expected_rows_fail(self):
        first, _ = self.observation_file('studio')
        second, _ = self.observation_file('studio')
        with self.assertRaisesRegex(ValueError, 'duplicate consumer across observation files'):
            report.build_report(self.expected_path, [first, second], now_ms=100)

        duplicate_expected = expected_document()
        duplicate_expected['bindings'].append(copy.deepcopy(duplicate_expected['bindings'][0]))
        self.expected_path.write_text(json.dumps(duplicate_expected), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'duplicate expected consumer'):
            report.build_report(self.expected_path, [], now_ms=100)

    def test_cli_requires_explicit_time_and_emits_deterministic_offline_report(self):
        path, _ = self.observation_file('studio')
        args = ['--expectations', str(self.expected_path), '--observation', str(path), '--now-ms', '100']
        output = []
        for _ in range(2):
            stream = io.StringIO()
            with redirect_stdout(stream):
                self.assertEqual(report.main(args), 0)
            output.append(stream.getvalue())
        self.assertEqual(output[0], output[1])
        parsed = json.loads(output[0])
        self.assertFalse(parsed['executed'])
        self.assertEqual(parsed['results'][1]['state'], 'unknown')


if __name__ == '__main__':
    unittest.main()
