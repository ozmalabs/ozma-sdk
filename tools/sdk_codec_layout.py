# SPDX-License-Identifier: MIT
"""Compile-only layout index and structural diff for the Ozma codec ABI."""
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile

FORMAT = 'org.ozma.sdk-codec-layout/1'
DIFF_FORMAT = 'org.ozma.sdk-codec-layout-diff/1'
TARGETS = {'bpfel', 'x86_64-linux-gnu'}
RECORD_FIELDS = {
    'ozma_encode_ctx': {'payload', 'stream_off', 'len', 'stream', 'mode', 'fin', 'reset', 'pad',
                        'reset_code'},
    'ozma_decode_ctx': {'plain', 'seq', 'len', 'flow', 'duplicate', 'pad'},
    'ozma_flush_ctx': {'seq', 'flow', 'event', 'pad'},
    'ozma_deliver_to': {'stream_off', 'stream', 'mode', 'fin', 'pad'},
}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _parse_layout_dump(dump, target, header_sha256):
    layouts = {}
    current = None
    header_pattern = re.compile(r'^\s*0\s+\|\s+struct\s+(\w+)\s*$')
    summary_pattern = re.compile(r'^\s*\|\s+\[sizeof=(\d+),\s*align=(\d+)\]\s*$')
    for line in dump.splitlines():
        header = header_pattern.match(line)
        if header:
            if current is not None:
                if not current.get('ignored'):
                    raise ValueError(f'incomplete clang record layout: {current["name"]}')
            name = header.group(1)
            _require(name not in layouts, f'duplicate clang record layout: {name}')
            current = {'name': name, 'fields': []} if name in RECORD_FIELDS else {'ignored': True}
            continue
        if current is None:
            continue
        summary = summary_pattern.match(line)
        if summary:
            if not current.get('ignored'):
                current['size'] = int(summary.group(1))
                current['alignment'] = int(summary.group(2))
                layouts[current['name']] = current
            current = None
            continue
        if current.get('ignored') or '|' not in line:
            continue
        offset_text, field_text = line.split('|', 1)
        offset_text = offset_text.strip()
        if not field_text.strip():
            continue
        if not re.fullmatch(r'\d+', offset_text):
            raise ValueError(f'unsupported clang field layout: {line.strip()}')
        field_match = re.fullmatch(r'\s*(.*?)\s+([A-Za-z_]\w*)\s*', field_text)
        if not field_match or not field_match.group(1):
            raise ValueError(f'unsupported clang field declaration: {line.strip()}')
        current['fields'].append({
            'name': field_match.group(2),
            'type': field_match.group(1).strip(),
            'offset': int(offset_text),
        })

    if current is not None:
        if not current.get('ignored'):
            raise ValueError(f'incomplete clang record layout: {current["name"]}')
    if set(layouts) != set(RECORD_FIELDS):
        missing = sorted(set(RECORD_FIELDS) - set(layouts))
        raise ValueError(f'incomplete codec ABI layouts; missing records: {missing}')

    result = []
    for name in sorted(layouts):
        record = layouts[name]
        fields = record['fields']
        names = [field['name'] for field in fields]
        _require(len(names) == len(set(names)), f'ambiguous layout field names: {name}')
        _require(RECORD_FIELDS[name] <= set(names), f'incomplete layout fields: {name}')
        _require(record['size'] > 0 and record['alignment'] > 0
                 and record['alignment'] & (record['alignment'] - 1) == 0,
                 f'unsupported size or alignment: {name}')
        _require(all(0 <= field['offset'] < record['size'] and field['type']
                     for field in fields), f'invalid field offset or type: {name}')
        result.append({
            'name': name,
            'size': record['size'],
            'alignment': record['alignment'],
            'fields': sorted(fields, key=lambda field: (field['offset'], field['name'])),
        })
    index = {'format': FORMAT, 'target': target, 'header_sha256': header_sha256,
             'records': result}
    _validate_index(index)
    return index


def index_header(header_path, target):
    """Compile the exact header with Clang syntax-only and index its record layouts."""
    _require(target in TARGETS, f'unsupported codec ABI target: {target}')
    header_path = Path(header_path).resolve()
    try:
        header_bytes = header_path.read_bytes()
    except OSError as exc:
        raise ValueError(f'unreadable codec ABI header: {header_path}') from exc
    digest = hashlib.sha256(header_bytes).hexdigest()
    with tempfile.TemporaryDirectory(prefix='ozma-codec-layout-') as directory:
        temp = Path(directory)
        copied_header = temp / 'ozma_codec_v1.h'
        copied_header.write_bytes(header_bytes)
        wrapper = temp / 'layout.c'
        wrapper.write_text('''#include "ozma_codec_v1.h"
_Static_assert(sizeof(struct ozma_encode_ctx) > 0, "complete");
_Static_assert(sizeof(struct ozma_decode_ctx) > 0, "complete");
_Static_assert(sizeof(struct ozma_flush_ctx) > 0, "complete");
_Static_assert(sizeof(struct ozma_deliver_to) > 0, "complete");
''')
        command = [
            '/usr/bin/clang', '-target', target, '-std=c11', '-x', 'c', '-fsyntax-only',
            '-Xclang', '-fdump-record-layouts-complete', str(wrapper),
        ]
        try:
            completed = subprocess.run(command, cwd=temp, capture_output=True, text=True,
                                       check=False, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError(f'clang layout compilation failed for {target}: {exc}') from exc
        if completed.returncode != 0:
            raise ValueError(f'clang layout compilation failed for {target}: {completed.stderr.strip()}')
        return _parse_layout_dump(completed.stdout + '\n' + completed.stderr, target, digest)


def _validate_index(index):
    _require(isinstance(index, dict) and index.get('format') == FORMAT,
             'invalid codec ABI layout index')
    _require(index.get('target') in TARGETS, 'unsupported codec ABI layout target')
    _require(isinstance(index.get('header_sha256'), str)
             and re.fullmatch(r'[0-9a-f]{64}', index['header_sha256']) is not None,
             'invalid codec ABI header digest')
    records = index.get('records')
    _require(isinstance(records, list), 'invalid codec ABI records')
    by_name = {}
    for record in records:
        _require(isinstance(record, dict) and record.get('name') in RECORD_FIELDS,
                 'invalid codec ABI record')
        name = record['name']
        _require(name not in by_name, f'ambiguous codec ABI record: {name}')
        _require(type(record.get('size')) is int and record['size'] > 0
                 and type(record.get('alignment')) is int and record['alignment'] > 0
                 and record['alignment'] & (record['alignment'] - 1) == 0
                 and record['size'] % record['alignment'] == 0,
                 f'invalid codec ABI size or alignment: {name}')
        fields = record.get('fields')
        _require(isinstance(fields, list), f'invalid codec ABI fields: {name}')
        field_names = set()
        offsets = set()
        for field in fields:
            _require(isinstance(field, dict) and isinstance(field.get('name'), str)
                     and bool(field['name']) and isinstance(field.get('type'), str)
                     and bool(field['type']) and type(field.get('offset')) is int
                     and 0 <= field['offset'] < record['size'],
                     f'invalid codec ABI field: {name}')
            _require(field['name'] not in field_names,
                     f'ambiguous codec ABI field: {name}.{field["name"]}')
            field_names.add(field['name'])
            _require(field['offset'] not in offsets, f'ambiguous codec ABI offset: {name}')
            offsets.add(field['offset'])
        _require(RECORD_FIELDS[name] <= field_names, f'incomplete codec ABI fields: {name}')
        by_name[name] = record
    _require(set(by_name) == set(RECORD_FIELDS), 'incomplete codec ABI record index')
    return by_name


def diff_layouts(before, after):
    """Report structural layout changes for the same explicit compiler target."""
    left = _validate_index(before)
    right = _validate_index(after)
    _require(before['target'] == after['target'], 'cannot compare different codec ABI targets')
    changes = []
    for name in sorted(RECORD_FIELDS):
        old = left[name]
        new = right[name]
        if old['size'] != new['size']:
            changes.append({'kind': 'size_changed', 'record': name,
                            'before': old['size'], 'after': new['size']})
        if old['alignment'] != new['alignment']:
            changes.append({'kind': 'alignment_changed', 'record': name,
                            'before': old['alignment'], 'after': new['alignment']})
        old_by_name = {field['name']: field for field in old['fields']}
        new_by_name = {field['name']: field for field in new['fields']}
        for field_name in sorted(set(old_by_name) - set(new_by_name)):
            changes.append({'kind': 'field_removed', 'record': name, 'field': field_name,
                            'before_offset': old_by_name[field_name]['offset']})
        for field_name in sorted(set(new_by_name) - set(old_by_name)):
            changes.append({'kind': 'field_added', 'record': name, 'field': field_name,
                            'after_offset': new_by_name[field_name]['offset']})
        for field_name in sorted(set(old_by_name) & set(new_by_name)):
            old_field = old_by_name[field_name]
            new_field = new_by_name[field_name]
            for key, kind in (('type', 'field_type_changed'), ('offset', 'field_offset_changed')):
                if old_field[key] != new_field[key]:
                    changes.append({'kind': kind, 'record': name, 'field': field_name,
                                    'before': old_field[key], 'after': new_field[key]})

        old_by_offset = {field['offset']: field for field in old['fields']}
        new_by_offset = {field['offset']: field for field in new['fields']}
        for offset in sorted(set(old_by_offset) & set(new_by_offset)):
            old_field = old_by_offset[offset]
            new_field = new_by_offset[offset]
            if old_field['name'] != new_field['name']:
                changes.append({'kind': 'field_name_at_offset_changed', 'record': name,
                                'offset': offset, 'before': old_field['name'],
                                'after': new_field['name']})

    changes.sort(key=lambda item: (item['record'], item.get('field', ''),
                                   item.get('offset', item.get('before_offset', item.get('after_offset', -1))),
                                   item['kind']))
    return {
        'format': DIFF_FORMAT,
        'target': before['target'],
        'before_header_sha256': before['header_sha256'],
        'after_header_sha256': after['header_sha256'],
        'header_digest_changed': before['header_sha256'] != after['header_sha256'],
        'changes': changes,
    }
