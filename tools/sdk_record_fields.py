# SPDX-License-Identifier: MIT
"""Deterministic offline index of fields in the invariant ledger's selected records."""
import json
from pathlib import Path, PurePosixPath
import sdk_graph as graph

ROOT = Path(__file__).resolve().parents[1]
FORMAT = 'org.ozma.sdk-record-fields/1'
BOUND_KEYS = (
    'minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum', 'multipleOf',
    'minLength', 'maxLength', 'minItems', 'maxItems', 'minProperties', 'maxProperties',
    'minContains', 'maxContains',
)


def _read_json(path):
    try:
        return json.loads(path.read_text(), object_pairs_hook=graph.unique)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f'invalid JSON source {path}: {exc}') from exc


def escape_pointer_segment(value):
    """Escape one JSON Pointer segment without interpreting the pointed-to value."""
    return str(value).replace('~', '~0').replace('/', '~1')


def _literal_refs(schema, pointer):
    """Collect literal $ref values at schema positions; never resolve them."""
    found = []

    for at, ref in graph.references(schema, pointer):
        if not isinstance(ref, str):
            raise ValueError(f'invalid reference at {at}')
        found.append({'pointer': at + '/$ref', 'value': ref})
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
    """Project selected records without following refs. Run graph.build separately for conformance."""
    root = Path(root).resolve()
    spec = root / 'spec'
    ledger = _read_json(spec / 'meta/invariants.json')
    registry = _read_json(spec / 'registry.json')
    if (not isinstance(ledger, dict) or set(ledger) != {'version', 'rules'}
            or type(ledger['version']) is not int or ledger['version'] != 1
            or not isinstance(ledger['rules'], list) or not ledger['rules']):
        raise ValueError('invalid invariant ledger for field index')
    if not isinstance(registry, dict) or not isinstance(registry.get('schemas'), list):
        raise ValueError('invalid schema registry for field index')

    documents = {}
    declared = set()
    for row in registry['schemas']:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str):
            raise ValueError('invalid schema registry row for field index')
        if row['id'] in declared:
            raise ValueError(f'duplicate schema ID: {row["id"]}')
        declared.add(row['id'])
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
        documents[row['id']] = (name, path)

    records = []
    seen = set()
    for rule in ledger['rules']:
        if not isinstance(rule, dict) or not all(isinstance(rule.get(key), str) and rule[key]
                                                 for key in ('id', 'subject', 'pointer')):
            raise ValueError('invalid invariant record selection')
        if rule['id'] in seen:
            raise ValueError(f'duplicate rule ID: {rule["id"]}')
        seen.add(rule['id'])
        if rule['subject'] not in documents:
            raise ValueError(f'unresolved record subject: {rule["subject"]}')
        schema_name, schema_path = documents[rule['subject']]
        document = _read_json(schema_path)
        record = graph.pointer(document, rule['pointer'])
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
