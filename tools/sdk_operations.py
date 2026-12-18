# SPDX-License-Identifier: MIT
"""Deterministic offline index of service-contract operations."""
import json
from pathlib import Path, PurePosixPath

from jsonschema import Draft202012Validator

import sdk_graph as graph
import sdk_record_fields

ROOT = Path(__file__).resolve().parents[1]
FORMAT = 'org.ozma.sdk-operations/1'
CONTRACT_SCHEMA = 'org.ozma.service-contract/1'
OPERATION_FACTS = ('input', 'output', 'failures', 'pattern', 'effects', 'repeatSafe',
                   'profiles', 'inputFrom')


def _read_json(path):
    try:
        return json.loads(path.read_text(), object_pairs_hook=graph.unique)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f'invalid JSON source {path}: {exc}') from exc


def _pointer(parent, *segments):
    return parent + ''.join('/' + sdk_record_fields.escape_pointer_segment(segment)
                            for segment in segments)


def _operation_fact(operation, keyword, pointer):
    present = keyword in operation
    if not present:
        return {'present': False, 'pointer': pointer}
    value = operation[keyword]
    if keyword in ('input', 'output'):
        if not isinstance(value, (dict, bool)):
            raise ValueError(f'operation {keyword} must be a schema at {pointer}')
        return {
            'present': True,
            'pointer': pointer,
            'schema': {
                'source': value,
                'index': sdk_record_fields._schema_projection(value, pointer),
            },
        }
    if keyword == 'failures':
        if not isinstance(value, dict):
            raise ValueError(f'operation failures must be an object at {pointer}')
        entries = []
        for name in sorted(value):
            schema_pointer = _pointer(pointer, name)
            schema = value[name]
            if not isinstance(schema, (dict, bool)):
                raise ValueError(f'failure payload must be a schema at {schema_pointer}')
            entries.append({
                'name': name,
                'pointer': schema_pointer,
                'schema': {
                    'source': schema,
                    'index': sdk_record_fields._schema_projection(schema, schema_pointer),
                },
            })
        return {'present': True, 'pointer': pointer, 'entries': entries}
    if keyword == 'pattern':
        if value not in ('read', 'write', 'call', 'subscribe', 'external'):
            raise ValueError(f'invalid operation pattern at {pointer}')
    elif keyword == 'effects':
        if (not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value)
                or len(value) != len(set(value))):
            raise ValueError(f'invalid operation effects at {pointer}')
    elif keyword == 'repeatSafe':
        if type(value) is not bool:
            raise ValueError(f'operation repeatSafe must be boolean at {pointer}')
    elif keyword == 'profiles':
        if not isinstance(value, list):
            raise ValueError(f'operation profiles must be an array at {pointer}')
        for index, profile in enumerate(value):
            if (not isinstance(profile, dict)
                    or not all(isinstance(profile.get(field), str) and profile[field]
                               for field in ('language', 'artifact'))
                    or type(profile.get('required')) is not bool
                    or set(profile) != {'language', 'artifact', 'required'}):
                raise ValueError(f'invalid operation profile at {pointer}/{index}')
    elif keyword == 'inputFrom':
        required = {'contract', 'revision', 'operation', 'resultField'}
        if (not isinstance(value, dict) or set(value) != required
                or any(not isinstance(value[field], str) or not value[field] for field in required)):
            raise ValueError(f'invalid operation inputFrom at {pointer}')
    return {'present': True, 'pointer': pointer, 'value': value}


def build_index(root=ROOT):
    """Index service-contract operation declarations without dereferencing payload refs."""
    root = Path(root).resolve()
    spec = root / 'spec'
    registry = _read_json(spec / 'registry.json')
    if (not isinstance(registry, dict) or not isinstance(registry.get('schemas'), list)
            or not isinstance(registry.get('documents'), list)):
        raise ValueError('invalid schema registry for operation index')

    # Use the SDK's own dialect and bundled metaschema, never a validator supplied by a contract.
    validator = Draft202012Validator(_read_json(ROOT / 'spec/schemas/core/service-contract-v1.schema.json'))
    contracts = []
    seen_ids = set()
    seen_contracts = set()
    for row in registry.get('documents', []):
        if not isinstance(row, dict) or not isinstance(row.get('id'), str):
            raise ValueError('invalid schema registry row for operation index')
        if row['id'] in seen_ids:
            raise ValueError(f'duplicate schema ID: {row["id"]}')
        seen_ids.add(row['id'])
        if 'path' not in row:
            raise ValueError(f'missing registry document path: {row["id"]}')
        name = row['path']
        if (not isinstance(name, str) or not name or '\\' in name
                or PurePosixPath(name).is_absolute() or PurePosixPath(name).as_posix() != name
                or '..' in PurePosixPath(name).parts):
            raise ValueError(f'invalid registry document path: {name!r}')
        path = (spec / name).resolve()
        if not path.is_relative_to(spec.resolve()) or not path.is_file():
            raise ValueError(f'invalid registry document path: {name}')
        if path.suffix != '.json':
            continue
        contract = _read_json(path)
        if not isinstance(contract, dict) or contract.get('schema') != CONTRACT_SCHEMA:
            continue
        identity = contract.get('id')
        revision = contract.get('revision')
        operations = contract.get('operations')
        if not isinstance(identity, str) or not identity or not isinstance(revision, str) or not revision:
            raise ValueError(f'missing contract identity or revision: {name}')
        if row['id'] != f'{identity}/{revision}':
            raise ValueError(f'contract registry identity mismatch: {name}')
        contract_key = (identity, revision)
        if contract_key in seen_contracts:
            raise ValueError(f'duplicate service contract identity: {identity}/{revision}')
        seen_contracts.add(contract_key)
        if not isinstance(operations, dict) or not operations:
            raise ValueError(f'missing contract operations: {name}')

        for operation_name in sorted(operations):
            operation = operations[operation_name]
            if not isinstance(operation_name, str) or not operation_name or not isinstance(operation, dict):
                raise ValueError(f'invalid operation declaration: {name}')
            operation_pointer = _pointer('/operations', operation_name)
            facts = {}
            for keyword in OPERATION_FACTS:
                keyword_pointer = _pointer(operation_pointer, keyword)
                facts[keyword] = _operation_fact(operation, keyword, keyword_pointer)
            contracts.append({
                'contract_id': identity,
                'contract_id_pointer': '/id',
                'revision': revision,
                'revision_pointer': '/revision',
                'schema_path': 'spec/' + name,
                'operation': operation_name,
                'pointer': operation_pointer,
                'facts': facts,
            })

        error = next(validator.iter_errors(contract), None)
        if error is not None:
            raise ValueError(f'invalid service contract {name} at {error.json_path}: {error.validator}')

    contracts.sort(key=lambda item: (item['contract_id'], item['revision'], item['operation'],
                                     item['schema_path']))
    return {'format': FORMAT, 'operations': contracts}
