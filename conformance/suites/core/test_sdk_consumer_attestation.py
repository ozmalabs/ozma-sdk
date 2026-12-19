# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_consumer_attestation as attestation


CONSUMERS = ('studio', 'ozagia', 'ozmaos', 'controller')


def expected_rows():
    return [
        {
            'consumer': consumer,
            'owner': f'{consumer}-owner',
            'owner_revision': 'owner-rev-7',
            'sdk_revision': 'sdk-rev-12',
            'consumer_revision': f'{consumer}-rev-3',
            'operation': 'lease.request',
            'direction': 'consumer_to_sdk',
            'scope': 'offline:lease-request',
            'target': f'{consumer}/resource-lease',
            'artifact_digest': 'a' * 64,
            'expires_at_ms': 101,
            'max_age_ms': 50,
        }
        for consumer in CONSUMERS
    ]


def observation_document():
    rows = []
    for row in expected_rows():
        rows.append({**row, 'status': 'observed', 'observed_at_ms': 50,
                     'expires_at_ms': 101, 'max_age_ms': 50})
    return {'format': attestation.FORMAT, 'observations': rows}


class SDKConsumerAttestation(unittest.TestCase):
    def compare(self, document=None, expected=None, now=100):
        return attestation.compare(
            observation_document() if document is None else document,
            expected_rows() if expected is None else expected,
            now_ms=now,
        )

    def test_synthetic_expected_bindings_match_for_all_four_consumers(self):
        result = self.compare()
        self.assertTrue(result['all_matched'])
        self.assertEqual(result['matched_consumers'], list(CONSUMERS))
        self.assertEqual([row['state'] for row in result['results']], ['matched'] * 4)
        self.assertEqual(result['authority'], 'none; offline structural comparison only')

    def test_missing_skipped_expired_and_too_old_never_match(self):
        document = observation_document()
        document['observations'] = document['observations'][1:]
        document['observations'][0]['status'] = 'skipped'
        document['observations'][1]['expires_at_ms'] = 100
        document['observations'][2]['max_age_ms'] = 49
        result = self.compare(document)
        self.assertFalse(result['all_matched'])
        states = {row['consumer']: row['state'] for row in result['results']}
        self.assertEqual(states, {
            'studio': 'missing',
            'ozagia': 'skipped',
            'ozmaos': 'stale',
            'controller': 'stale',
        })
        self.assertEqual(result['matched_consumers'], [])

    def test_expiry_equality_is_stale_and_max_age_equality_is_fresh(self):
        document = observation_document()
        document['observations'][0]['expires_at_ms'] = 100
        document['observations'][1]['max_age_ms'] = 50
        result = self.compare(document)
        states = {row['consumer']: row['state'] for row in result['results']}
        self.assertEqual(states['studio'], 'stale')
        self.assertEqual(states['ozagia'], 'matched')

        document['observations'][1]['max_age_ms'] = 49
        result = self.compare(document)
        self.assertEqual(result['results'][1]['state'], 'stale')

    def test_observer_cannot_extend_independent_freshness_limits(self):
        document = observation_document()
        document['observations'][0].update(expires_at_ms=150, max_age_ms=100)
        for expiry, age, state in [(101, 100, 'stale'), (150, 50, 'stale'), (150, 51, 'matched')]:
            expected = expected_rows()
            expected[0].update(expires_at_ms=expiry, max_age_ms=age)
            with self.subTest(expiry=expiry, age=age):
                self.assertEqual(self.compare(document, expected, now=101)['results'][0]['state'], state)
        self.assertEqual(self.compare(document, now=49)['matched_consumers'], [])
        for field in ('expires_at_ms', 'max_age_ms'):
            expected = expected_rows()
            expected[0][field] = True
            with self.assertRaisesRegex(ValueError, 'bounded exact integer'):
                self.compare(document, expected)

    def test_each_binding_dimension_is_compared_independently(self):
        fields = (
            'owner', 'owner_revision', 'sdk_revision', 'consumer_revision',
            'operation', 'direction', 'scope', 'target', 'artifact_digest',
        )
        for field in fields:
            document = observation_document()
            document['observations'][0][field] = 'b' * 64 if field == 'artifact_digest' else 'wrong'
            with self.subTest(field=field):
                result = self.compare(document)
                self.assertEqual(result['results'][0]['state'], 'mismatch')
                self.assertEqual(result['results'][0]['mismatches'], [field])
                self.assertNotIn('studio', result['matched_consumers'])

    def test_wrong_target_and_other_binding_mismatches_are_never_matched(self):
        document = observation_document()
        row = document['observations'][3]
        row['target'] = 'another-consumer/target'
        row['consumer_revision'] = 'outdated-revision'
        result = self.compare(document)
        controller = result['results'][3]
        self.assertEqual(controller['state'], 'mismatch')
        self.assertEqual(controller['mismatches'], ['consumer_revision', 'target'])

    def test_duplicate_json_members_and_ambiguous_rows_are_rejected(self):
        duplicate_json = '{"format":"org.ozma.sdk-consumer-observations/1",' \
            '"observations":[],"observations":[]}'
        with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
            attestation.parse_observations(duplicate_json)
        duplicate_nested = ('{"format":"org.ozma.sdk-consumer-observations/1","observations":['
                            '{"consumer":"studio","consumer":"ozagia"}]}')
        with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
            attestation.parse_observations(duplicate_nested)

        document = observation_document()
        document['observations'].append(copy.deepcopy(document['observations'][0]))
        with self.assertRaisesRegex(ValueError, 'ambiguous duplicate observation'):
            self.compare(document)

        expected = expected_rows()
        expected.append(copy.deepcopy(expected[0]))
        with self.assertRaisesRegex(ValueError, 'duplicate expected consumer'):
            self.compare(expected=expected)

    def test_malformed_versions_rows_and_clock_are_rejected(self):
        document = observation_document()
        document['format'] = 'org.ozma.sdk-consumer-observations/2'
        with self.assertRaisesRegex(ValueError, 'unsupported observation format'):
            attestation.parse_observations(json.dumps(document))

        for field, bad in (('observed_at_ms', True), ('expires_at_ms', 100.0), ('max_age_ms', -1)):
            mutated = observation_document()
            mutated['observations'][0][field] = bad
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'bounded exact integer'):
                self.compare(mutated)

        with self.assertRaisesRegex(ValueError, 'now_ms must be'):
            self.compare(now=True)

    def test_excessive_json_depth_is_a_validation_error(self):
        with self.assertRaises(ValueError):
            attestation.parse_observations('[' * 25000 + ']' * 25000)

    def test_empty_interval_is_invalid(self):
        document = observation_document()
        row = document['observations'][0]
        row['expires_at_ms'] = row['observed_at_ms']
        with self.assertRaises(ValueError):
            self.compare(document)

    def test_interval_start_is_inclusive(self):
        document = observation_document()
        row = document['observations'][0]
        result = self.compare(document, now=row['observed_at_ms'])
        self.assertTrue(result['all_matched'])


if __name__ == '__main__':
    unittest.main()
