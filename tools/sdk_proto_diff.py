# SPDX-License-Identifier: MIT
"""Offline structural diff for indexed protobuf FileDescriptorSet inputs."""
import sdk_proto_index

FORMAT = 'org.ozma.sdk-proto-diff/1'


def _flatten_messages(files):
    messages = {}

    def visit(message, file_name):
        name = message['name']
        if name in messages:
            raise ValueError(f'ambiguous indexed protobuf message: {name}')
        messages[name] = (file_name, message)
        for nested in message['nested_messages']:
            visit(nested, file_name)

    for file in files:
        for message in file['messages']:
            visit(message, file['name'])
    return messages


def _reserved_number(message, number):
    return any(row['start'] <= number < row['end'] for row in message['reserved_ranges'])


def _field_presence(syntax, field):
    if field['label'] == 'LABEL_REPEATED':
        return 'repeated'
    if field['proto3_optional']:
        return 'proto3_optional'
    if field['oneof'] is not None:
        return 'real_oneof:' + field['oneof']
    if syntax == 'proto2' or field['type'] in ('TYPE_MESSAGE', 'TYPE_GROUP'):
        return 'explicit'
    return 'implicit'


def _event(kind, file_name, message, **facts):
    return {'kind': kind, 'file': file_name, 'message': message, **facts}


def _diff_indexes(before, after):
    changes = []
    before_files = {item['name']: item for item in before['files']}
    after_files = {item['name']: item for item in after['files']}
    for name in sorted(set(before_files) - set(after_files)):
        changes.append(_event('source_file_removed', name, None))
    for name in sorted(set(after_files) - set(before_files)):
        changes.append(_event('source_file_added', name, None))

    for name in sorted(set(before_files) & set(after_files)):
        left_file = before_files[name]
        right_file = after_files[name]
        if left_file['package'] != right_file['package']:
            changes.append(_event('package_changed', name, None,
                                  before=left_file['package'], after=right_file['package']))
        if left_file['syntax'] != right_file['syntax']:
            changes.append(_event('syntax_changed', name, None,
                                  before=left_file['syntax'], after=right_file['syntax']))

    left_messages = _flatten_messages(before['files'])
    right_messages = _flatten_messages(after['files'])
    for name in sorted(set(left_messages) - set(right_messages)):
        file_name, _ = left_messages[name]
        changes.append(_event('message_removed', file_name, name))
    for name in sorted(set(right_messages) - set(left_messages)):
        file_name, _ = right_messages[name]
        changes.append(_event('message_added', file_name, name))

    for name in sorted(set(left_messages) & set(right_messages)):
        left_file_name, left_message = left_messages[name]
        right_file_name, right_message = right_messages[name]
        if left_file_name != right_file_name:
            changes.append(_event('message_source_changed', right_file_name, name,
                                  before=left_file_name, after=right_file_name))
        file_left = before_files[left_file_name]
        file_right = after_files[right_file_name]
        if left_message['reserved_ranges'] != right_message['reserved_ranges']:
            changes.append(_event('reserved_ranges_changed', right_file_name, name,
                                  before=left_message['reserved_ranges'],
                                  after=right_message['reserved_ranges']))
        if left_message['reserved_names'] != right_message['reserved_names']:
            changes.append(_event('reserved_names_changed', right_file_name, name,
                                  before=left_message['reserved_names'],
                                  after=right_message['reserved_names']))

        left_fields = {field['number']: field for field in left_message['fields']}
        right_fields = {field['number']: field for field in right_message['fields']}
        for number in sorted(set(left_fields) - set(right_fields)):
            field = left_fields[number]
            reserved = _reserved_number(right_message, number)
            changes.append(_event('field_removed_reserved' if reserved else 'field_removed_unreserved',
                                  right_file_name, name, field_number=number, field_name=field['name'],
                                  number_reserved=reserved, name_reserved=field['name'] in right_message['reserved_names']))
        for number, field in right_fields.items():
            if field['name'] in left_message['reserved_names']:
                changes.append(_event('reserved_name_reused', right_file_name, name,
                                      field_number=number, field_name=field['name']))
        for number in sorted(set(right_fields) - set(left_fields)):
            field = right_fields[number]
            if _reserved_number(left_message, number):
                changes.append(_event('reserved_number_reused', right_file_name, name,
                                      field_number=number, field_name=field['name']))
            changes.append(_event('field_added', right_file_name, name,
                                  field_number=number, field_name=field['name']))

        for number in sorted(set(left_fields) & set(right_fields)):
            left_field = left_fields[number]
            right_field = right_fields[number]
            if left_field['name'] != right_field['name']:
                changes.append(_event('field_name_changed', right_file_name, name,
                                      field_number=number, before=left_field['name'],
                                      after=right_field['name']))
            for key, kind in (('type', 'field_type_changed'), ('type_name', 'field_type_name_changed'),
                              ('label', 'field_label_changed')):
                if left_field[key] != right_field[key]:
                    changes.append(_event(kind, right_file_name, name, field_number=number,
                                          before=left_field[key], after=right_field[key]))
            if left_field['oneof'] != right_field['oneof']:
                changes.append(_event('field_oneof_changed', right_file_name, name,
                                      field_number=number, before=left_field['oneof'],
                                      after=right_field['oneof']))
            if left_field['proto3_optional'] != right_field['proto3_optional']:
                changes.append(_event('field_proto3_optional_changed', right_file_name, name,
                                      field_number=number, before=left_field['proto3_optional'],
                                      after=right_field['proto3_optional']))
            left_presence = _field_presence(file_left['syntax'], left_field)
            right_presence = _field_presence(file_right['syntax'], right_field)
            if left_presence != right_presence:
                changes.append(_event('field_presence_changed', right_file_name, name,
                                      field_number=number, before=left_presence, after=right_presence))

    opaque_changes = []
    for name in sorted(set(before_files) | set(after_files)):
        old = before_files.get(name, {})
        new = after_files.get(name, {})
        if old.get('descriptor_sha256') != new.get('descriptor_sha256'):
            opaque_changes.append({
                'file': name,
                'status': 'unknown',
                'before_sha256': old.get('descriptor_sha256'),
                'after_sha256': new.get('descriptor_sha256'),
                'before_descriptor_wire_base64': old.get('descriptor_wire_base64'),
                'after_descriptor_wire_base64': new.get('descriptor_wire_base64'),
            })

    changes.sort(key=lambda item: (
        item['file'], item['message'] or '', item.get('field_number', 0), item['kind'],
    ))
    return {'format': FORMAT, 'changes': changes, 'unclassified_descriptor_changes': opaque_changes}


def compare_descriptor_sets(before, after):
    """Compare two descriptor sets without making a compatibility determination."""
    before_index = sdk_proto_index.index_descriptor_set(before)
    after_index = sdk_proto_index.index_descriptor_set(after)
    return _diff_indexes(before_index, after_index)
