# SPDX-License-Identifier: MIT
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_proto_diff as proto_diff


class SDKProtoDiffTests(unittest.TestCase):
    @staticmethod
    def _compile(source, filename='version.proto'):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'proto'
            root.mkdir()
            source_path = root / filename
            source_path.parent.mkdir(parents=True, exist_ok=True)
            source_path.write_text(source)
            output = Path(directory) / 'descriptor.pb'
            subprocess.run(['/usr/bin/protoc', f'--proto_path={root}',
                            f'--descriptor_set_out={output}', filename],
                           check=True, capture_output=True, text=True)
            return output.read_bytes()

    @staticmethod
    def _kinds(diff):
        return [change['kind'] for change in diff['changes']]

    def test_actual_version_proto_and_projected_field_mutations(self):
        source = (ROOT / 'spec/proto/ozma/v1/version.proto').read_text()
        baseline = self._compile(source, 'ozma/v1/version.proto')
        unchanged = proto_diff.compare_descriptor_sets(baseline, baseline)
        self.assertEqual(unchanged['changes'], [])
        self.assertEqual(unchanged['unclassified_descriptor_changes'], [])

        cases = [
            ('uint32 major = 1;', 'uint64 major = 1;', 'field_type_changed'),
            ('uint32 major = 1;', 'uint32 primary = 1;', 'field_name_changed'),
            ('  uint32 minor = 2;\n', '', 'field_removed_unreserved'),
            ('uint32 minor = 2;', 'repeated uint32 minor = 2;', 'field_label_changed'),
            ('uint32 major = 1;', 'optional uint32 major = 1;',
             'field_proto3_optional_changed'),
            ('uint32 major = 1;', 'oneof major_choice { uint32 major = 1; }',
             'field_oneof_changed'),
        ]
        for old, new, expected_kind in cases:
            with self.subTest(expected_kind=expected_kind):
                self.assertIn(old, source)
                changed_source = source.replace(old, new, 1)
                after = self._compile(changed_source, 'ozma/v1/version.proto')
                diff = proto_diff.compare_descriptor_sets(baseline, after)
                self.assertIn(expected_kind, self._kinds(diff))
                sort_keys = [(item['file'], item['message'] or '', item.get('field_number', 0),
                              item['kind']) for item in diff['changes']]
                self.assertEqual(sort_keys, sorted(sort_keys))

        proto2 = source.replace('syntax = "proto3";', 'syntax = "proto2";')
        proto2 = proto2.replace('  uint32 major = 1;', '  optional uint32 major = 1;')
        proto2 = proto2.replace('  uint32 minor = 2;', '  optional uint32 minor = 2;')
        syntax_diff = proto_diff.compare_descriptor_sets(
            baseline, self._compile(proto2, 'ozma/v1/version.proto'))
        self.assertIn('syntax_changed', self._kinds(syntax_diff))
        self.assertIn('field_presence_changed', self._kinds(syntax_diff))

    def test_reserved_reuse_and_reserved_vs_unreserved_removal(self):
        old_reserved = '''syntax = "proto3"; package sample;
message Record { reserved 7; reserved "retired"; }
'''
        reused = '''syntax = "proto3"; package sample;
message Record { int32 current = 7; string retired = 8; }
'''
        diff = proto_diff.compare_descriptor_sets(self._compile(old_reserved), self._compile(reused))
        self.assertIn('reserved_number_reused', self._kinds(diff))
        self.assertIn('reserved_name_reused', self._kinds(diff))

        old_field = '''syntax = "proto3"; package sample;
message Record { string value = 3; }
'''
        unreserved = '''syntax = "proto3"; package sample;
message Record { }
'''
        reserved = '''syntax = "proto3"; package sample;
message Record { reserved 3; reserved "value"; }
'''
        unreserved_diff = proto_diff.compare_descriptor_sets(
            self._compile(old_field), self._compile(unreserved))
        self.assertIn('field_removed_unreserved', self._kinds(unreserved_diff))
        reserved_diff = proto_diff.compare_descriptor_sets(
            self._compile(old_field), self._compile(reserved))
        self.assertIn('field_removed_reserved', self._kinds(reserved_diff))

    def test_name_reservations_are_independent_of_numbers(self):
        before = self._compile('syntax="proto3"; message M { reserved "retired"; string x=1; }')
        removed = self._compile('syntax="proto3"; message M { reserved "x"; }')
        renamed = self._compile('syntax="proto3"; message M { string retired=1; }')
        changes = proto_diff.compare_descriptor_sets(before, removed)['changes']
        row = next(c for c in changes if c['kind'] == 'field_removed_unreserved')
        self.assertTrue(row['name_reserved'])
        self.assertFalse(row['number_reserved'])
        self.assertIn('reserved_name_reused', self._kinds(proto_diff.compare_descriptor_sets(before, renamed)))

    def test_repeated_presence_and_opaque_file_moves(self):
        before = self._compile('syntax="proto3"; message M { string x=1; }')
        after = self._compile('syntax="proto3"; message M { repeated string x=1; }', 'other.proto')
        result = proto_diff.compare_descriptor_sets(before, after)
        change = next(c for c in result['changes'] if c['kind'] == 'field_presence_changed')
        self.assertEqual(change['after'], 'repeated')
        added, removed = result['unclassified_descriptor_changes']
        self.assertIsNone(added['before_sha256'])
        self.assertTrue(added['after_descriptor_wire_base64'])
        self.assertIsNone(removed['after_sha256'])
        self.assertTrue(removed['before_descriptor_wire_base64'])

    def test_nested_qualified_message_matching(self):
        old = '''syntax = "proto3"; package sample;
message Outer { message Inner { string value = 1; } }
'''
        new = old.replace('string value', 'bytes value')
        diff = proto_diff.compare_descriptor_sets(self._compile(old), self._compile(new))
        change = next(item for item in diff['changes'] if item['kind'] == 'field_type_changed')
        self.assertEqual(change['message'], 'sample.Outer.Inner')

    def test_descriptor_changes_outside_projection_remain_unknown(self):
        source = (ROOT / 'spec/proto/ozma/v1/version.proto').read_text()
        changed = source.replace('syntax = "proto3";',
                                 'syntax = "proto3";\noption java_package = "sample.changed";')
        diff = proto_diff.compare_descriptor_sets(
            self._compile(source, 'ozma/v1/version.proto'),
            self._compile(changed, 'ozma/v1/version.proto'))
        self.assertEqual(diff['changes'], [])
        self.assertEqual(diff['unclassified_descriptor_changes'][0]['status'], 'unknown')
        unknown = diff['unclassified_descriptor_changes'][0]
        self.assertNotEqual(unknown['before_descriptor_wire_base64'],
                            unknown['after_descriptor_wire_base64'])

    def test_protoc_rejects_invalid_mutation_without_artifacts_in_checkout(self):
        invalid = '''syntax = "proto3"; package sample;
message Record { string first = 1; string second = 1; }
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'invalid.proto'
            source.write_text(invalid)
            output = root / 'invalid.pb'
            result = subprocess.run(['/usr/bin/protoc', f'--proto_path={root}',
                                     f'--descriptor_set_out={output}', 'invalid.proto'],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
