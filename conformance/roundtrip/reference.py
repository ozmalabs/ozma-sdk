# SPDX-License-Identifier: MIT
"""JSON source-preserving reference adapter for the native round-trip suite."""
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1]
sys.path.insert(0, str(SDK / 'tools'))
from contract_ir import IR, lower, raise_json, unique
from terminal_graph import Unsupported, native_observation as terminal_observation, verify as verify_terminal_graph
from service_dispatch import TEXT_OBSERVERS


def native_observation(dialect, data):
    observe = TEXT_OBSERVERS.get(dialect)
    return observe(data) if observe else terminal_observation(dialect, data)


# Field types of ozma.v1.ValueType (spec/proto/ozma/v1/data.proto).
FIELD_TYPES = {'sint', 'uint', 'real', 'bool', 'string', 'enum', 'bytes', 'timestamp'}


def validate(source, profile):
    doc = json.loads(source, object_pairs_hook=unique)
    if profile.get('fieldTypes'):
        for field in doc.get('fields', []):
            if field.get('type') not in FIELD_TYPES:
                raise ValueError(f'unrecognised field type {field.get("type")!r}')
    if 'schema' in profile:
        schema = json.loads((SDK / 'spec/schemas' / profile['schema']).read_text())
        Draft202012Validator(schema).validate(doc)
    if profile.get('verify'):
        # Rules beyond the schema, for example vault-graph custody and release.
        __import__(profile['verify']).verify(doc)
    if profile.get('terminalGraph'):
        verify_terminal_graph(doc)

def lower_text(data, dialect):
    # One term per line, terminator included, so bytes are recovered exactly.
    lines = data.decode('utf-8').splitlines(keepends=True)
    native_observation(dialect, data)
    return {'schema': IR, 'language': dialect,
            'root': {'op': 'text:document', 'args': [{'op': 'text:line', 'args': [l]} for l in lines]}}

def raise_text(ir):
    terms = ir['root']['args'] if ir['root']['op'] == 'text:document' else None
    if terms is None or any(not isinstance(t, dict) or t.get('op') != 'text:line'
                            or len(t.get('args', [])) != 1 or not isinstance(t['args'][0], str) for t in terms):
        raise ValueError('unsupported text term')
    data = ''.join(t['args'][0] for t in terms).encode('utf-8')
    if lower_text(data, ir['language']) != ir:
        raise ValueError('invalid line placement')
    return data


def main():
    operation, dialect = sys.argv[1:]
    profile = json.loads((HERE / 'profiles.json').read_text()).get(dialect)
    if profile is None:
        raise ValueError('unsupported native dialect')
    data = sys.stdin.buffer.read()
    if profile.get('codec') == 'text':
        if operation == 'import':
            return json.dumps(lower_text(data, dialect)).encode()
        if operation in ('export', 'observe'):
            ir = json.loads(data, object_pairs_hook=unique)
            if ir['language'] != dialect:
                raise ValueError('unsupported cross-dialect export')
            source = raise_text(ir)
            return source if operation == 'export' else json.dumps(native_observation(dialect, source)).encode()
        raise ValueError('unknown operation')
    if operation == 'import':
        source = data.decode('utf-8')
        validate(source, profile)
        return json.dumps(lower(source, dialect)).encode()
    if operation in ('export', 'observe'):
        ir = json.loads(data, object_pairs_hook=unique)
        if ir['language'] != dialect:
            raise ValueError('unsupported cross-dialect export')
        source = raise_json(ir)
        validate(source, profile)
        return source.encode('utf-8')
    raise ValueError('unknown operation')


if __name__ == '__main__':
    try:
        output = main()
    except (ValueError, ValidationError, KeyError, UnicodeDecodeError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
    sys.stdout.buffer.write(output)
