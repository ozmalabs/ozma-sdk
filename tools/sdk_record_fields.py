# SPDX-License-Identifier: MIT
"""Deterministic offline index of fields in the invariant ledger's selected records."""
import json
from pathlib import Path, PurePosixPath
import re

ROOT = Path(__file__).resolve().parents[1]
FORMAT = 'org.ozma.sdk-record-fields/1'
BOUND_KEYS = (
    'minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum', 'multipleOf',
    'minLength', 'maxLength', 'minItems', 'maxItems', 'minProperties', 'maxProperties',
    'minContains', 'maxContains',
)
SCHEMA_MAP_KEYWORDS = ('$defs', 'properties', 'patternProperties', 'dependentSchemas')
SCHEMA_LIST_KEYWORDS = ('allOf', 'anyOf', 'oneOf', 'prefixItems')
SCHEMA_SINGLE_KEYWORDS = (
    'additionalProperties', 'items', 'contains', 'propertyNames', 'unevaluatedItems',
    'unevaluatedProperties', 'not', 'if', 'then', 'else', 'contentSchema',
)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON member: {key}')
        result[key] = value
    return result


def _read_json(path):
    try:
        return json.loads(path.read_text(), object_pairs_hook=_unique_object)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f'invalid JSON source {path}: {exc}') from exc


def escape_pointer_segment(value):
    """Escape one JSON Pointer segment without interpreting the pointed-to value."""
    return str(value).replace('~', '~0').replace('/', '~1')


def resolve_pointer(document, pointer):
    if pointer == '':
        return document
    if not isinstance(pointer, str) or not pointer.startswith('/'):
        raise ValueError(f'invalid source pointer: {pointer!r}')
    current = document
    for raw in pointer[1:].split('/'):
        if '~' in raw:
            if re.search(r'~(?![01])', raw):
                raise ValueError(f'invalid source pointer escape: {pointer}')
        part = raw.replace('~1', '/').replace('~0', '~')
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdecimal() and (part == '0' or not part.startswith('0')):
            try:
                current = current[int(part)]
            except IndexError as exc:
                raise ValueError(f'unresolved source pointer: {pointer}') from exc
        else:
            raise ValueError(f'unresolved source pointer: {pointer}')
    return current


def _literal_refs(schema, pointer):
    """Collect literal $ref values at schema positions; never resolve them."""
    found = []

    def visit(value, at):
        if isinstance(value, bool):
            return
        if not isinstance(value, dict):
            return
        if '$ref' in value:
            found.append({'pointer': at + '/$ref', 'value': value['$ref']})
        for keyword in SCHEMA_MAP_KEYWORDS:
            children = value.get(keyword)
            if isinstance(children, dict):
                for name, child in children.items():
                    visit(child, at + '/' + keyword + '/' + escape_pointer_segment(name))
        for keyword in SCHEMA_LIST_KEYWORDS:
            children = value.get(keyword)
            if isinstance(children, list):
                for index, child in enumerate(children):
                    visit(child, at + '/' + keyword + '/' + str(index))
        for keyword in SCHEMA_SINGLE_KEYWORDS:
            if keyword in value:
                visit(value[keyword], at + '/' + keyword)

    visit(schema, pointer)
    return sorted(found, key=lambda item: (item['pointer'], str(item['value'])))


def _index_field(name, schema, pointer, required):
    if not isinstance(schema, (dict, bool)):
        raise ValueError(f'field schema must be an object or boolean: {pointer}')
    result = {
        'name': name,
        'pointer': pointer,
        'required': required,
        'declared_type': {'present': isinstance(schema, dict) and 'type' in schema},
        'default': {'present': isinstance(schema, dict) and 'default' in schema},
        'bounds': {},
        'refs': _literal_refs(schema, pointer),
    }
    if isinstance(schema, dict):
        if 'type' in schema:
            result['declared_type']['value'] = schema['type']
        if 'default' in schema:
            result['default']['value'] = schema['default']
        result['bounds'] = {key: schema[key] for key in BOUND_KEYS if key in schema}
    return result


def build_index(root=ROOT):
    """Index the seven ledger-selected record schemas with literal, non-followed metadata."""
    root = Path(root).resolve()
    spec = root / 'spec'
    ledger = _read_json(spec / 'meta/invariants.json')
    registry = _read_json(spec / 'registry.json')
    if not isinstance(ledger, dict) or type(ledger.get('version')) is not int \
            or ledger['version'] != 1 or not isinstance(ledger.get('rules'), list):
        raise ValueError('invalid invariant ledger for field index')
    if not isinstance(registry, dict) or not isinstance(registry.get('schemas'), list):
        raise ValueError('invalid schema registry for field index')

    documents = {}
    for row in registry['schemas']:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str):
            raise ValueError('invalid schema registry row for field index')
        if 'document' not in row:
            continue
        name = row['document']
        if (not isinstance(name, str) or not name or '\\' in name
                or PurePosixPath(name).is_absolute() or PurePosixPath(name).as_posix() != name
                or '..' in PurePosixPath(name).parts):
            raise ValueError(f'invalid registry schema path: {name!r}')
        path = (spec / name).resolve()
        if not path.is_relative_to(spec.resolve()) or not path.is_file():
            raise ValueError(f'invalid registry schema path: {name}')
        if row['id'] in documents and documents[row['id']] != (name, path):
            raise ValueError(f'ambiguous registry schema ID: {row["id"]}')
        documents[row['id']] = (name, path)

    records = []
    for rule in ledger['rules']:
        if not isinstance(rule, dict) or not all(isinstance(rule.get(key), str) and rule[key]
                                                 for key in ('id', 'subject', 'pointer')):
            raise ValueError('invalid invariant record selection')
        if rule['subject'] not in documents:
            raise ValueError(f'unresolved record subject: {rule["subject"]}')
        schema_name, schema_path = documents[rule['subject']]
        document = _read_json(schema_path)
        record = resolve_pointer(document, rule['pointer'])
        if not isinstance(record, dict) or not isinstance(record.get('properties'), dict):
            raise ValueError(f'selected record has no properties object: {rule["id"]}')
        required = record.get('required', [])
        if not isinstance(required, list) or any(not isinstance(name, str) for name in required):
            raise ValueError(f'invalid required field list: {rule["id"]}')
        if len(required) != len(set(required)):
            raise ValueError(f'duplicate required field: {rule["id"]}')
        missing = set(required) - set(record['properties'])
        if missing:
            raise ValueError(f'required field lacks property schema: {rule["id"]}: {sorted(missing)}')
        fields = []
        for name in sorted(record['properties']):
            field_pointer = rule['pointer'] + '/properties/' + escape_pointer_segment(name)
            fields.append(_index_field(name, record['properties'][name], field_pointer, name in required))
        records.append({
            'rule_id': rule['id'],
            'subject': rule['subject'],
            'schema_path': 'spec/' + schema_name,
            'record_pointer': rule['pointer'],
            'fields': fields,
        })
    return {'format': FORMAT, 'records': records}
