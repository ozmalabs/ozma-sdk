# SPDX-License-Identifier: MIT
"""Deterministic offline graph of the SDK registry, references and reviewed invariants."""
import argparse
from collections import Counter, deque
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import unquote, urldefrag, urljoin

from schema_registry import load_registry

ROOT = Path(__file__).resolve().parents[1]
DIALECT = 'https://json-schema.org/draft/2020-12/schema'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(items):
    result = {}
    for key, value in items:
        require(key not in result, f'duplicate JSON key: {key}')
        result[key] = value
    return result


def pointer(doc, fragment):
    if not fragment:
        return doc
    require(fragment.startswith('/') and not re.search(r'~(?![01])', fragment),
            f'unsupported JSON pointer: {fragment}')
    for part in fragment[1:].split('/'):
        key = part.replace('~1', '/').replace('~0', '~')
        if isinstance(doc, list):
            require(re.fullmatch('0|[1-9][0-9]*', key) and int(key) < len(doc),
                    f'unresolved array pointer: {fragment}')
            doc = doc[int(key)]
        else:
            require(isinstance(doc, dict) and key in doc, f'unresolved pointer: {fragment}')
            doc = doc[key]
    return doc


def references(schema, path=''):
    # Traverse schema-valued keywords only. A literal $ref in an example is data.
    if isinstance(schema, bool):
        return
    require(isinstance(schema, dict), f'invalid schema at {path}')
    require(not (path and '$id' in schema) and not {'$dynamicRef', '$anchor', '$dynamicAnchor'} & schema.keys(),
            f'unsupported reference scope at {path}')
    if '$ref' in schema:
        yield path, schema['$ref']
    for name in ('$defs', 'properties', 'patternProperties', 'dependentSchemas'):
        for key, value in schema.get(name, {}).items():
            escaped = key.replace('~', '~0').replace('/', '~1')
            yield from references(value, f'{path}/{name}/{escaped}')
    for name in ('anyOf', 'oneOf', 'allOf', 'prefixItems'):
        for index, value in enumerate(schema.get(name, [])):
            yield from references(value, f'{path}/{name}/{index}')
    for name in ('additionalProperties', 'items', 'contains', 'propertyNames', 'unevaluatedItems',
                 'unevaluatedProperties', 'not', 'if', 'then', 'else', 'contentSchema'):
        if name in schema:
            yield from references(schema[name], f'{path}/{name}')


def build(root=ROOT):
    root = root.resolve()
    spec = root / 'spec'
    nodes, edges, hashes, schemas = {}, set(), {}, {}

    def read(name, as_json=True):
        path = (root / name).resolve()
        require(path.is_relative_to(root) and path.is_file(), f'invalid source: {name}')
        data = path.read_bytes()
        hashes[name] = hashlib.sha256(data).hexdigest()
        if as_json:
            try:
                return json.loads(data, object_pairs_hook=unique)
            except ValueError as exc:
                raise ValueError(f'{name}: {exc}') from exc

    def node(key, kind, **attrs):
        value = dict(kind=kind, **attrs)
        require(key not in nodes or nodes[key] == value, f'conflicting node: {key}')
        nodes[key] = value

    def edge(source, kind, target, detail=''):
        edges.add((source, kind, target, detail))

    registry = read('spec/registry.json')
    index = load_registry(spec)
    declared = set()
    for section, field in [('schemas', 'document'), ('documents', 'path')]:
        for row in registry[section]:
            key = row['id']
            require(key not in declared, f'duplicate registry id: {key}')
            declared.add(key)
            require(all(isinstance(row.get(k), str) and row[k].strip() for k in ('id', 'owner', 'status')),
                    f'missing identity or stewardship: {key}')
            node(key, 'marker' if field not in row else 'declaration', owner=row['owner'], status=row['status'])
            if field in row:
                edge(key, 'defined_by', str(index[key].relative_to(root)))
    for path in sorted({p for p in index.values() if p is not None}):
        name = str(path.relative_to(root))
        data = read(name, path.suffix == '.json')
        if name.endswith('.schema.json'):
            require(data.get('$schema') == DIALECT, f'unsupported schema dialect: {name}')
            schemas[name] = data
            node(name, 'schema', uri=data['$id'])
            if data['$id'] not in declared:
                node(data['$id'], 'alias')
                edge(data['$id'], 'defined_by', name)
        else:
            node(name, 'document')
            if isinstance(data, dict) and 'schema' in data:
                require(index.get(data['schema']) is not None, f'unknown schema: {name}')
                edge(name, 'declares_schema', data['schema'])
                if data['schema'] == 'org.ozma.service-contract/1':
                    identity = f"{data['id']}/{data['revision']}"
                    require(index.get(identity) == path, f'contract revision mismatch: {name}')
                if data['schema'] == 'org.ozma.web-service/1':
                    identity = f"{data['contract']}/{data['revision']}"
                    require(index.get(identity) is not None, f'unknown web contract: {identity}')
                    contract = read(str(index[identity].relative_to(root)))
                    require(contract.get('schema') == 'org.ozma.service-contract/1' and
                            set(data['routes']) <= set(contract['operations']), f'invalid route binding: {name}')
                    edge(name, 'binds', identity)
    for path in spec.rglob('*.schema.json'):
        require(str(path.relative_to(root)) in schemas, f'unregistered schema: {path.name}')
    for row in registry['schemas']:
        if 'document' in row:
            data = schemas[str(index[row['id']].relative_to(root))]
            tag = data.get('properties', {}).get('schema', {}).get('const')
            require(tag is None or tag == row['id'], f'discriminator mismatch: {row["id"]}')
    node(DIALECT, 'external_dialect')
    for name, data in schemas.items():
        for at, ref in references(data):
            uri, fragment = urldefrag(urljoin(data['$id'], ref))
            if uri == DIALECT and not fragment:
                target = DIALECT
            else:
                require(index.get(uri) is not None, f'{name}{at}: unknown schema ref {ref}')
                target = str(index[uri].relative_to(root))
                require(target in schemas and isinstance(pointer(schemas[target], unquote(fragment)), (dict, bool)),
                        f'{name}{at}: target is not a schema: {ref}')
            edge(name, 'ref', target, f'{at} -> {ref}')

    meta = read('spec/meta/invariants.json')
    require(meta['version'] == 1 and meta['rules'], 'invalid invariant ledger')
    for rule in meta['rules']:
        require(set(rule) <= {'id', 'subject', 'pointer', 'binding', 'fields', 'types', 'refs', 'absent',
                              'depends', 'prose', 'check', 'meaning'}, 'unknown invariant attribute')
        rid, subject = 'invariant:' + rule['id'], rule['subject']
        require(rid not in nodes and subject in declared and index[subject], f'invalid rule: {rid}')
        name = str(index[subject].relative_to(root))
        record = pointer(schemas[name], rule['pointer'])
        if 'binding' in rule:
            binding = pointer(schemas[name], rule['binding'])
            require(binding.get('$ref') == '#' + rule['pointer'], f'{rid}: record binding changed')
        fields = set(rule['fields'])
        require(record.get('type') == 'object' and record.get('additionalProperties') is False and
                fields and len(fields) == len(rule['fields']) == len(record['required']) and
                fields == set(record['required']) and not set(rule.get('absent', ())) & record['properties'].keys() and
                fields <= record['properties'].keys(), f'{rid}: closed record or required fields changed')
        for group, keyword in [('types', 'type'), ('refs', '$ref')]:
            for field, value in rule.get(group, {}).items():
                require(field in fields and record['properties'][field].get(keyword) == value,
                        f'{rid}: {field} {keyword} changed')
        node(rid, 'invariant', meaning=rule['meaning'], fields=sorted(fields), owner=nodes[subject]['owner'],
             pointer=rule['pointer'], types=rule.get('types', {}), refs=rule.get('refs', {}),
             absent=rule.get('absent', []), binding=rule.get('binding'))
        edge(rid, 'constrains', subject, rule['pointer'])
        for key in rule['depends']:
            require(key in declared and index[key] is not None, f'{rid}: unresolved dependency {key}')
            edge(subject, 'depends_on', key, rid)
        for field, kind in [('prose', 'explained_by'), ('check', 'check_source')]:
            source = rule[field]
            read(source, False)
            if source not in nodes:
                node(source, field)
            edge(rid, kind, source)
    require(all(a in nodes and b in nodes for a, _, b, _ in edges), 'dangling graph edge')
    return {'version': 1, 'sources': hashes, 'nodes': nodes,
            'edges': [dict(source=a, kind=k, target=b, detail=d) for a, k, b, d in sorted(edges)]}


def explain(graph, key):
    require(key in graph['nodes'], f'unknown node: {key}')
    edges = graph['edges']
    files = {e['target'] for e in edges if e['source'] == key and e['kind'] == 'defined_by'}
    if graph['nodes'][key]['kind'] == 'schema':
        files.add(key)
    ids = {key} | {e['source'] for e in edges if e['kind'] == 'defined_by' and e['target'] in files}
    rules = {e['source'] for e in edges if e['kind'] == 'constrains' and e['target'] in ids}
    if graph['nodes'][key]['kind'] == 'invariant':
        rules.add(key)
    return {'subject': key, 'definition': graph['nodes'][key], 'files': sorted(files),
            'identities': sorted(ids), 'invariants': {r: graph['nodes'][r] for r in sorted(rules)},
            'relationships': [e for e in edges if e['source'] in ids | rules | files
                              and e['kind'] != 'defined_by' and e['source'] != e['target']],
            'coverage': 'declared only; check links are not passing receipts'}


def impact(graph, key):
    require(key in graph['nodes'], f'unknown node: {key}')
    reverse = {}
    for e in graph['edges']:
        reverse.setdefault(e['target'], set()).add(e['source'])
        if e['kind'] == 'defined_by':
            reverse.setdefault(e['source'], set()).add(e['target'])
    queue, previous = deque([key]), {key: None}
    while queue:
        current = queue.popleft()
        for other in sorted(reverse.get(current, ())):
            if other not in previous:
                previous[other] = current
                queue.append(other)
    return previous


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument('--impact', help='exact registry ID, invariant ID or repository path')
    mode.add_argument('--explain', help='show declared rules and immediate dependencies')
    mode.add_argument('--json', action='store_true', help='emit the full graph')
    args = cli.parse_args()
    graph = build()
    result = {'nodes': Counter(x['kind'] for x in graph['nodes'].values()),
              'edges': Counter(x['kind'] for x in graph['edges'])}
    if args.impact:
        result = impact(graph, args.impact)
    elif args.explain:
        result = explain(graph, args.explain)
    elif args.json:
        result = graph
    print(json.dumps(result, sort_keys=True, indent=2))
