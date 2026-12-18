# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_record_compare as compare


class SDKRecordCompare(unittest.TestCase):
    def test_real_selected_record_schemas_compare_offline(self):
        schema = json.loads((ROOT / 'spec/schemas/core/resource-lease-v1.schema.json').read_text())
        result = compare.compare_records(schema, '/$defs/lease', schema, '/$defs/enforcementEvent')
        self.assertEqual(result['format'], 'org.ozma.sdk-record-compare/1')
        self.assertTrue(result['left_reachable_targets'])
        self.assertTrue(result['changed_paths'])

    def test_self_and_mutual_reference_cycles_terminate(self):
        document = {'$defs': {
            'self': {'$ref': '#/$defs/self'},
            'left': {'$ref': '#/$defs/right'},
            'right': {'$ref': '#/$defs/left'},
        }}
        self_result = compare.compare_records(document, '/$defs/self', document, '/$defs/self')
        self.assertEqual(self_result['left_reachable_targets'], [])
        self.assertEqual(self_result['changed_paths'], [])
        mutual = compare.compare_records(document, '/$defs/left', document, '/$defs/left')
        self.assertEqual(mutual['left_reachable_targets'], ['/$defs/right'])
        self.assertEqual(mutual['right_reachable_targets'], ['/$defs/right'])
        self.assertEqual(mutual['changed_paths'], [])

    def test_reachable_target_changes_are_reported_but_unrelated_defs_are_ignored(self):
        left = {
            '$defs': {'target': {'type': 'string'}, 'unrelated': {'type': 'string'}},
            'properties': {'record': {'properties': {'value': {'$ref': '#/$defs/target'}}}},
        }
        right = {
            '$defs': {'target': {'type': 'integer'}, 'unrelated': {'type': 'boolean'}},
            'properties': {'record': {'properties': {'value': {'$ref': '#/$defs/target'}}}},
        }
        result = compare.compare_records(left, '/properties/record', right, '/properties/record')
        self.assertEqual(result['changed_paths'], ['/$defs/target/type'])
        self.assertNotIn('/$defs/unrelated/type', result['changed_paths'])

    def test_escaped_local_pointer_resolves_and_reports_exact_target_path(self):
        left = {
            '$defs': {'a/b~c': {'type': 'string'}},
            'record': {'properties': {'value': {'$ref': '#/$defs/a~1b~0c'}}},
        }
        right = {
            '$defs': {'a/b~c': {'type': 'integer'}},
            'record': {'properties': {'value': {'$ref': '#/$defs/a~1b~0c'}}},
        }
        result = compare.compare_records(left, '/record', right, '/record')
        self.assertEqual(result['left_reachable_targets'], ['/$defs/a~1b~0c'])
        self.assertEqual(result['changed_paths'], ['/$defs/a~1b~0c/type'])

    def test_json_types_distinguish_false_from_zero(self):
        left = {'record': {'properties': {'tag': {'const': False}}}}
        right = {'record': {'properties': {'tag': {'const': 0}}}}
        result = compare.compare_records(left, '/record', right, '/record')
        self.assertEqual(result['changed_paths'], ['/properties/tag/const'])

    def test_missing_external_and_unsupported_refs_fail_closed(self):
        for reference in ('#/$defs/missing', 'https://example.invalid/schema', '#anchor'):
            with self.subTest(reference=reference):
                document = {'record': {'$ref': reference}}
                with self.assertRaises(ValueError):
                    compare.compare_records(document, '/record', document, '/record')

    def test_target_matching_other_root_is_still_compared(self):
        left = {'a': {'$ref': '#/b'}, 'b': {'type': 'string'}}
        right = {'b': {'$ref': '#/b'}}
        for args in [(left, '/a', right, '/b'), (right, '/b', left, '/a')]:
            self.assertEqual(compare.compare_records(*args)['changed_paths'], ['/b/$ref', '/b/type'])

    def test_invalid_fragment_cannot_alias_an_existing_key(self):
        for ref, key in [('#/%FF', '\ufffd'), ('#/%zz', '%zz'), ('#/a\nb', 'ab')]:
            document = {'record': {'$ref': ref}, key: {}}
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                compare.compare_records(document, '/record', document, '/record')

    def test_nested_resource_scope_at_target_is_not_a_document_root(self):
        document = {'record': {'$ref': '#/target'}, 'target': {'$id': 'nested'}}
        with self.assertRaisesRegex(ValueError, 'unsupported schema'):
            compare.compare_records(document, '/record', document, '/record')

    def test_unsupported_reference_scope_fails_closed(self):
        document = {'record': {'properties': {'nested': {'$id': 'nested'}}}}
        with self.assertRaisesRegex(ValueError, 'unsupported schema'):
            compare.compare_records(document, '/record', document, '/record')


if __name__ == '__main__':
    unittest.main()
