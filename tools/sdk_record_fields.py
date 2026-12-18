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
COMPOSITION_KEYS = ('allOf', 'oneOf', 'anyOf')
SCHEMA_MAP_KEYS = ('$defs', 'properties', 'patternProperties', 'dependentSchemas')
SCHEMA_LIST_KEYS = (*COMPOSITION_KEYS, 'prefixItems')
SCHEMA_SINGLE_KEYS = (
    'additionalProperties', 'items', 'contains', 'propertyNames', 'unevaluatedItems',
    'unevaluatedProperties', 'not', 'if', 'then', 'else', 'contentSchema',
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


def _inline_tag_candidates(schema, pointer):
    """Collect literal const/enum evidence on inline properties without judging exclusivity."""
    if isinstance(schema, bool):
        return []
    if not isinstance(schema, dict):
        raise ValueError(f'field schema must be an object or boolean: {pointer}')

    candidates = []
    required = schema.get('required', [])
    if (not isinstance(required, list) or any(not isinstance(name, str) for name in required)
            or len(required) != len(set(required))):
        raise ValueError(f'malformed required list at {pointer}/required')

    properties = schema.get('properties', {})
    if not isinstance(properties, dict):
        raise ValueError(f'malformed properties object at {pointer}/properties')
    for name, child in sorted(properties.items()):
        child_pointer = pointer + '/properties/' + escape_pointer_segment(name)
        if not isinstance(child, (dict, bool)):
            raise ValueError(f'malformed inline property schema at {child_pointer}')
        if isinstance(child, dict) and ('const' in child or 'enum' in child):
            if 'enum' in child and (not isinstance(child['enum'], list) or not child['enum']):
                raise ValueError(f'malformed enum at {child_pointer}/enum')
            candidate = {
                'name': name,
                'pointer': child_pointer,
                'required': name in required,
                'const': {'present': 'const' in child},
                'enum': {'present': 'enum' in child},
            }
            for keyword in ('const', 'enum'):
                if keyword in child:
                    candidate[keyword]['pointer'] = child_pointer + '/' + keyword
                    candidate[keyword]['value'] = child[keyword]
            candidates.append(candidate)
        candidates.extend(_inline_tag_candidates(child, child_pointer))

    for keyword in SCHEMA_MAP_KEYS:
        if keyword == 'properties' or keyword not in schema:
            continue
        children = schema[keyword]
        if not isinstance(children, dict):
            raise ValueError(f'malformed {keyword} schema map at {pointer}/{keyword}')
        for name, child in sorted(children.items()):
            child_pointer = pointer + '/' + keyword + '/' + escape_pointer_segment(name)
            candidates.extend(_inline_tag_candidates(child, child_pointer))

    for keyword in SCHEMA_LIST_KEYS:
        if keyword not in schema:
            continue
        children = schema[keyword]
        if not isinstance(children, list) or (keyword in COMPOSITION_KEYS and not children):
            raise ValueError(f'malformed {keyword} alternatives at {pointer}/{keyword}')
        for index, child in enumerate(children):
            child_pointer = pointer + '/' + keyword + '/' + str(index)
            if not isinstance(child, (dict, bool)):
                raise ValueError(f'malformed {keyword} branch at {child_pointer}')
            candidates.extend(_inline_tag_candidates(child, child_pointer))

    for keyword in SCHEMA_SINGLE_KEYS:
        if keyword in schema:
            child_pointer = pointer + '/' + keyword
            candidates.extend(_inline_tag_candidates(schema[keyword], child_pointer))
    return candidates


def _schema_projection(schema, pointer):
    if not isinstance(schema, (dict, bool)):
        raise ValueError(f'field schema must be an object or boolean: {pointer}')
    if isinstance(schema, bool):
        return {
            'schema_kind': 'boolean',
            'boolean_schema': schema,
            'declared_type': {'present': False},
            'default': {'present': False},
            'const': {'present': False},
            'enum': {'present': False},
            'bounds': {},
            'refs': [],
            'branches': {},
            'tag_candidates': [],
        }

    result = {
        'schema_kind': 'object',
        'declared_type': {'present': 'type' in schema},
        'default': {'present': 'default' in schema},
        'const': {'present': 'const' in schema},
        'enum': {'present': 'enum' in schema},
        'bounds': {key: schema[key] for key in BOUND_KEYS if key in schema},
        'refs': [],
        'branches': {},
        'tag_candidates': _inline_tag_candidates(schema, pointer),
    }
    for field, keyword in [('declared_type', 'type'), ('default', 'default'),
                           ('const', 'const'), ('enum', 'enum')]:
        if keyword in schema:
            result[field]['value'] = schema[keyword]
    for keyword in COMPOSITION_KEYS:
        if keyword not in schema:
            continue
        alternatives = schema[keyword]
        if not isinstance(alternatives, list) or not alternatives:
            raise ValueError(f'malformed {keyword} alternatives at {pointer}/{keyword}')
        branches = []
        for index, alternative in enumerate(alternatives):
            branch_pointer = f'{pointer}/{keyword}/{index}'
            if not isinstance(alternative, (dict, bool)):
                raise ValueError(f'malformed {keyword} branch at {branch_pointer}')
            branches.append({
                'pointer': branch_pointer,
                'schema': _schema_projection(alternative, branch_pointer),
            })
        result['branches'][keyword] = branches
    result['refs'] = _literal_refs(schema, pointer)
    return result


def _index_field(name, schema, pointer, required):
    return {
        'name': name,
        'pointer': pointer,
        'required': required,
        **_schema_projection(schema, pointer),
    }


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
