# SPDX-License-Identifier: MIT
"""Deterministic index of protobuf wire facts from a FileDescriptorSet."""
import base64
import hashlib
from collections import Counter
from pathlib import PurePosixPath

from google.protobuf import descriptor_pb2

FORMAT = 'org.ozma.sdk-proto-index/1'
SUPPORTED_SYNTAX = {'', 'proto2', 'proto3'}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _enum_name(enum_type, value, context):
    try:
        return enum_type.Name(value)
    except ValueError as exc:
        raise ValueError(f'unsupported protobuf enum value {value} at {context}') from exc


def _index_message(message, package, parent, file_name, identities, syntax):
    _require(bool(message.name), f'missing protobuf message name in {file_name}')
    local_name = '.'.join(part for part in (parent, message.name) if part)
    qualified = '.'.join(part for part in (package, local_name) if part)
    _require(qualified not in identities, f'ambiguous protobuf message identity: {qualified}')
    identities.add(qualified)

    oneof_names = [oneof.name for oneof in message.oneof_decl]
    _require(all(name for name in oneof_names) and len(oneof_names) == len(set(oneof_names)),
             f'ambiguous oneof identity in {qualified}')
    members = Counter(f.oneof_index for f in message.field if f.HasField('oneof_index'))
    fields = []
    field_names = set()
    field_numbers = set()
    for field in message.field:
        context = f'{qualified}.{field.name or "<unnamed>"}'
        _require(bool(field.name), f'missing protobuf field name at {context}')
        _require(field.name not in field_names, f'ambiguous protobuf field name: {context}')
        _require(field.HasField('number') and field.number > 0,
                 f'invalid protobuf field number at {context}')
        _require(field.number <= 536870911, f'protobuf field number exceeds maximum at {context}')
        _require(not 19000 <= field.number <= 19999, f'implementation-reserved field number at {context}')
        _require(field.number not in field_numbers, f'ambiguous protobuf field number: {qualified}.{field.number}')
        _require(field.HasField('type') and field.HasField('label'),
                 f'missing protobuf field type or label at {context}')
        field_type = _enum_name(descriptor_pb2.FieldDescriptorProto.Type, field.type, context)
        field_label = _enum_name(descriptor_pb2.FieldDescriptorProto.Label, field.label, context)
        _require(syntax != 'proto3' or field_label != 'LABEL_REQUIRED',
                 f'required field in proto3 at {context}')
        oneof = None
        if field.HasField('oneof_index'):
            _require(0 <= field.oneof_index < len(oneof_names),
                     f'out-of-range protobuf oneof index at {context}')
            oneof = oneof_names[field.oneof_index]
            _require(field_label == 'LABEL_OPTIONAL', f'invalid oneof label at {context}')
        proto3_optional = bool(field.proto3_optional)
        _require(not proto3_optional or (syntax == 'proto3' and oneof is not None
                                         and members[field.oneof_index] == 1),
                 f'invalid proto3_optional synthetic oneof at {context}')
        fields.append({
            'name': field.name,
            'number': field.number,
            'type': field_type,
            'label': field_label,
            'type_name': field.type_name if field.HasField('type_name') else None,
            'oneof': oneof,
            'proto3_optional': proto3_optional,
        })
        field_names.add(field.name)
        field_numbers.add(field.number)

    reserved_ranges = []
    for value in message.reserved_range:
        _require(0 < value.start < value.end <= 536870912,
                 f'invalid reserved field range in {qualified}')
        reserved_ranges.append({'start': value.start, 'end': value.end})
    reserved_ranges.sort(key=lambda item: (item['start'], item['end']))
    for previous, current in zip(reserved_ranges, reserved_ranges[1:]):
        _require(previous['end'] <= current['start'], f'overlapping reserved field ranges in {qualified}')
    reserved_names = list(message.reserved_name)
    _require(len(reserved_names) == len(set(reserved_names)),
             f'duplicate reserved field name in {qualified}')
    reserved_name_set = set(reserved_names)
    for field in fields:
        _require(field['name'] not in reserved_name_set,
                 f'protobuf field name is reserved: {qualified}.{field["name"]}')
        _require(not any(value['start'] <= field['number'] < value['end']
                         for value in reserved_ranges),
                 f'protobuf field number is reserved: {qualified}.{field["number"]}')

    result = {
        'name': qualified,
        'fields': sorted(fields, key=lambda item: (item['number'], item['name'])),
        'reserved_ranges': reserved_ranges,
        'reserved_names': sorted(reserved_names),
        'nested_messages': [],
    }
    nested = []
    for child in message.nested_type:
        nested.append(_index_message(child, package, local_name, file_name, identities, syntax))
    result['nested_messages'] = sorted(nested, key=lambda item: item['name'])
    return result


def index_descriptor_set(descriptor_set):
    """Index a parsed FileDescriptorSet, retaining source descriptor digests."""
    if isinstance(descriptor_set, (bytes, bytearray, memoryview)):
        parsed = descriptor_pb2.FileDescriptorSet()
        try:
            parsed.ParseFromString(bytes(descriptor_set))
        except Exception as exc:  # protobuf parse exceptions vary by runtime version
            raise ValueError(f'invalid FileDescriptorSet: {exc}') from exc
        descriptor_set = parsed
    _require(isinstance(descriptor_set, descriptor_pb2.FileDescriptorSet),
             'expected protobuf FileDescriptorSet')
    _require(bool(descriptor_set.file), 'FileDescriptorSet has no files')

    files = []
    file_names = set()
    message_identities = set()
    for source in descriptor_set.file:
        name = source.name
        _require(bool(name), 'protobuf source file has no name')
        path = PurePosixPath(name)
        _require(not path.is_absolute() and bool(path.parts) and
                 all(part not in ('.', '..') for part in path.parts) and path.as_posix() == name,
                 f'invalid protobuf source file name: {name}')
        _require(name not in file_names, f'ambiguous protobuf source file: {name}')
        file_names.add(name)
        syntax = source.syntax
        _require(syntax in SUPPORTED_SYNTAX,
                 f'unsupported protobuf syntax {syntax!r} in {name}')
        if hasattr(source, 'edition') and source.HasField('edition'):
            raise ValueError(f'unsupported protobuf edition in {name}')
        package = source.package
        messages = [_index_message(message, package, '', name, message_identities, syntax)
                    for message in source.message_type]
        serialized = source.SerializeToString(deterministic=True)
        files.append({
            'name': name,
            'package': package,
            'syntax': syntax or 'proto2',
            'syntax_declared': bool(syntax),
            'descriptor_sha256': hashlib.sha256(serialized).hexdigest(),
            'descriptor_wire_base64': base64.b64encode(serialized).decode('ascii'),
            'messages': sorted(messages, key=lambda item: item['name']),
        })
    return {'format': FORMAT, 'files': sorted(files, key=lambda item: item['name'])}
