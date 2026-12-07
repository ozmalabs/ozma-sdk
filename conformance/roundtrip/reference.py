# SPDX-License-Identifier: MIT
"""JSON source-preserving reference adapter for the native round-trip suite."""
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1]
sys.path.insert(0, str(SDK / 'tools'))
from contract_ir import lower, raise_json, unique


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


def main():
    operation, dialect = sys.argv[1:]
    profile = json.loads((HERE / 'profiles.json').read_text()).get(dialect)
    if profile is None:
        raise ValueError('unsupported native dialect')
    data = sys.stdin.buffer.read()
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
    except (ValueError, ValidationError, KeyError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
    sys.stdout.buffer.write(output)
