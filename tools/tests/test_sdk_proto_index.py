# SPDX-License-Identifier: MIT
import base64
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from google.protobuf import descriptor_pb2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_proto_index as proto_index


class SDKProtoIndexTests(unittest.TestCase):
    def _compile(self, temporary, relative_name, source):
        proto_root = Path(temporary) / 'proto'
        source_path = proto_root / relative_name
        source_path.parent.mkdir(parents=True, exist_ok=True)
        source_path.write_text(source)
        descriptor_path = Path(temporary) / 'set.pb'
        subprocess.run([
            '/usr/bin/protoc', f'--proto_path={proto_root}',
            f'--descriptor_set_out={descriptor_path}', relative_name,
        ], check=True, capture_output=True, text=True)
        return proto_index.index_descriptor_set(descriptor_path.read_bytes())

    @staticmethod
    def _index_mutation(descriptor_data):
        if isinstance(descriptor_data, descriptor_pb2.FileDescriptorSet):
            descriptor_data = descriptor_data.SerializeToString(deterministic=True)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'mutated.pb'
            path.write_bytes(descriptor_data)
            return proto_index.index_descriptor_set(path.read_bytes())

    @staticmethod
    def _descriptor_set(syntax='proto3'):
        result = descriptor_pb2.FileDescriptorSet()
        file_proto = result.file.add()
        file_proto.name = 'sample.proto'
        file_proto.package = 'sample'
        file_proto.syntax = syntax
        message = file_proto.message_type.add()
        message.name = 'Record'
        field = message.field.add()
        field.name = 'value'
        field.number = 1
        field.type = descriptor_pb2.FieldDescriptorProto.TYPE_STRING
        field.label = descriptor_pb2.FieldDescriptorProto.LABEL_OPTIONAL
        return result

    def test_actual_version_proto_compiles_and_indexes(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self._compile(directory, 'ozma/v1/version.proto',
                                   (ROOT / 'spec/proto/ozma/v1/version.proto').read_text())
        self.assertEqual(result['format'], 'org.ozma.sdk-proto-index/1')
        self.assertEqual(len(result['files']), 1)
        file_index = result['files'][0]
        self.assertEqual(file_index['name'], 'ozma/v1/version.proto')
        self.assertEqual(file_index['syntax'], 'proto3')
        descriptor_wire = base64.b64decode(file_index['descriptor_wire_base64'], validate=True)
        self.assertEqual(hashlib.sha256(descriptor_wire).hexdigest(), file_index['descriptor_sha256'])
        retained = descriptor_pb2.FileDescriptorProto.FromString(descriptor_wire)
        self.assertEqual(retained.name, 'ozma/v1/version.proto')
        message = next(item for item in file_index['messages']
                       if item['name'] == 'ozma.v1.ProtocolVersion')
        self.assertEqual(message['fields'], [
            {'name': 'major', 'number': 1, 'type': 'TYPE_UINT32', 'label': 'LABEL_OPTIONAL',
             'type_name': None, 'oneof': None, 'proto3_optional': False},
            {'name': 'minor', 'number': 2, 'type': 'TYPE_UINT32', 'label': 'LABEL_OPTIONAL',
             'type_name': None, 'oneof': None, 'proto3_optional': False},
        ])
        self.assertEqual(proto_index.index_descriptor_set(
            self._compile_bytes(ROOT / 'spec/proto/ozma/v1/version.proto')),
            result)

    @staticmethod
    def _compile_bytes(source_path):
        with tempfile.TemporaryDirectory() as directory:
            proto_root = Path(directory) / 'proto'
            target = proto_root / 'ozma/v1/version.proto'
            target.parent.mkdir(parents=True)
            shutil.copyfile(source_path, target)
            output = Path(directory) / 'version.pb'
            subprocess.run(['/usr/bin/protoc', f'--proto_path={proto_root}',
                            f'--descriptor_set_out={output}', 'ozma/v1/version.proto'],
                           check=True, capture_output=True, text=True)
            return output.read_bytes()

    def test_nested_messages_oneofs_optional_and_reserved_facts(self):
        source = '''syntax = "proto3";
package sample.wire;
message Outer {
  reserved 2 to 4;
  reserved "old_name";
  oneof selection { string text = 1; int32 count = 5; }
  optional string maybe = 6;
  message Inner { bool enabled = 1; }
}
'''
        with tempfile.TemporaryDirectory() as directory:
            result = self._compile(directory, 'outer.proto', source)
        outer = result['files'][0]['messages'][0]
        self.assertEqual(outer['name'], 'sample.wire.Outer')
        self.assertEqual(outer['reserved_ranges'], [{'start': 2, 'end': 5}])
        self.assertEqual(outer['reserved_names'], ['old_name'])
        fields = {field['name']: field for field in outer['fields']}
        self.assertEqual(fields['text']['oneof'], 'selection')
        self.assertFalse(fields['text']['proto3_optional'])
        self.assertEqual(fields['maybe']['oneof'], '_maybe')
        self.assertTrue(fields['maybe']['proto3_optional'])
        self.assertEqual(outer['nested_messages'][0]['name'], 'sample.wire.Outer.Inner')

    def test_ambiguous_file_message_and_field_identities_reject(self):
        descriptor_set = self._descriptor_set()
        descriptor_set.file.add().CopyFrom(descriptor_set.file[0])
        with self.assertRaisesRegex(ValueError, 'ambiguous protobuf source file'):
            self._index_mutation(descriptor_set)

        descriptor_set = self._descriptor_set()
        duplicate = descriptor_set.file.add()
        duplicate.CopyFrom(descriptor_set.file[0])
        duplicate.name = 'second.proto'
        with self.assertRaisesRegex(ValueError, 'ambiguous protobuf message identity'):
            self._index_mutation(descriptor_set)

        for mutation, message in [
                ('number', 'ambiguous protobuf field number'),
                ('name', 'ambiguous protobuf field name')]:
            with self.subTest(mutation=mutation):
                descriptor_set = self._descriptor_set()
                second = descriptor_set.file[0].message_type[0].field.add()
                second.CopyFrom(descriptor_set.file[0].message_type[0].field[0])
                if mutation == 'name':
                    second.number = 2
                else:
                    second.name = 'other'
                with self.assertRaisesRegex(ValueError, message):
                    self._index_mutation(descriptor_set)

    def test_unsupported_syntax_unknown_types_and_oneof_indexes_reject(self):
        descriptor_set = self._descriptor_set('edition2023')
        with self.assertRaisesRegex(ValueError, 'unsupported protobuf syntax'):
            self._index_mutation(descriptor_set)

        descriptor_set = self._descriptor_set()
        encoded = descriptor_set.SerializeToString()
        # Same-width substitution preserves every enclosing length prefix.
        self.assertEqual(encoded.count(b'\x28\x09'), 1)
        unknown_type = encoded.replace(b'\x28\x09', b'\x28\x7f', 1)
        descriptor_pb2.FileDescriptorSet.FromString(unknown_type)
        with self.assertRaisesRegex(ValueError, 'missing protobuf field type or label'):
            self._index_mutation(unknown_type)

        descriptor_set = self._descriptor_set()
        descriptor_set.file[0].message_type[0].field[0].oneof_index = 4
        with self.assertRaisesRegex(ValueError, 'out-of-range protobuf oneof index'):
            self._index_mutation(descriptor_set)

    def test_invalid_presence_and_implementation_reserved_numbers(self):
        for syntax in ('proto2', 'proto3'):
            data = self._descriptor_set(syntax)
            message = data.file[0].message_type[0]
            message.oneof_decl.add(name='_value')
            message.field[0].oneof_index = 0
            message.field[0].proto3_optional = True
            if syntax == 'proto3':
                message.field.add(name='other', number=2, type=9, label=1, oneof_index=0)
            with self.subTest(syntax=syntax), self.assertRaisesRegex(ValueError, 'synthetic oneof'):
                self._index_mutation(data)
        for number in (19000, 19999):
            data = self._descriptor_set()
            data.file[0].message_type[0].field[0].number = number
            with self.assertRaisesRegex(ValueError, 'implementation-reserved'):
                self._index_mutation(data)

    def test_reserved_number_and_duplicate_reserved_name_reject(self):
        descriptor_set = self._descriptor_set()
        message = descriptor_set.file[0].message_type[0]
        reserved = message.reserved_range.add()
        reserved.start = 1
        reserved.end = 2
        with self.assertRaisesRegex(ValueError, 'protobuf field number is reserved'):
            self._index_mutation(descriptor_set)

        descriptor_set = self._descriptor_set()
        message = descriptor_set.file[0].message_type[0]
        message.reserved_name.extend(['old', 'old'])
        with self.assertRaisesRegex(ValueError, 'duplicate reserved field name'):
            self._index_mutation(descriptor_set)


if __name__ == '__main__':
    unittest.main()
