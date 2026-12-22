# SPDX-License-Identifier: MIT
"""Deterministic offline graph of the SDK registry, references and reviewed invariants."""
import argparse
from collections import Counter, defaultdict, deque
import hashlib
import json
from pathlib import Path, PurePosixPath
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
            wire_tag = data.get('x-ozma-wire-discriminator')
            # Only this reviewed legacy identifier may differ. A document
            # cannot self-authorize an arbitrary discriminator alias.
            if row['id'] == 'org.ozma.graph-workload/1':
                require(tag == wire_tag == 'ozma.graph-workload/v1', 'workload discriminator mismatch')
            else:
                require(wire_tag is None and (tag is None or tag == row['id']),
                    f'discriminator mismatch: {row["id"]}')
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
    require(isinstance(meta, dict) and set(meta) == {'version', 'rules'},
            'invalid invariant ledger: expected exact version/rules keys')
    require(type(meta['version']) is int and meta['version'] == 1,
            'invalid invariant ledger: version must be integer 1')
    require(isinstance(meta['rules'], list) and bool(meta['rules']),
            'invalid invariant ledger: rules must be a nonempty list')
    required_rule_fields = {'id', 'subject', 'pointer', 'fields', 'depends', 'prose', 'check', 'meaning'}
    allowed_rule_fields = required_rule_fields | {'binding', 'types', 'refs', 'absent'}
    for position, rule in enumerate(meta['rules']):
        require(isinstance(rule, dict), f'invalid invariant rule at index {position}: expected object')
        require(required_rule_fields <= set(rule),
                f'invalid invariant rule at index {position}: missing required fields')
        require(set(rule) <= allowed_rule_fields, 'unknown invariant attribute')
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
    result = {'version': 1, 'sources': hashes, 'nodes': nodes,
              'edges': [dict(source=a, kind=k, target=b, detail=d) for a, k, b, d in sorted(edges)]}
    validate_graph(result)
    return result


def validate_graph_envelope(graph):
    """Validate the constant-size v1 graph envelope before public graph operations."""
    require(type(graph) is dict, 'invalid graph: expected object')
    require(set(graph) == {'version', 'sources', 'nodes', 'edges'},
            'invalid graph: expected exact version/sources/nodes/edges keys')
    require(type(graph['version']) is int and graph['version'] == 1,
            'invalid graph: version must be integer 1')
    require(isinstance(graph['sources'], dict), 'invalid graph: sources must be an object')
    require(isinstance(graph['nodes'], dict), 'invalid graph: nodes must be an object')
    require(isinstance(graph['edges'], list), 'invalid graph: edges must be an array')


def validate_graph(graph):
    """Validate a complete graph snapshot without reading or mutating external state."""
    validate_graph_envelope(graph)
    for name, digest in graph['sources'].items():
        require(isinstance(name, str) and bool(name.strip()),
                'invalid graph: source names must be nonempty strings')
        path = PurePosixPath(name)
        require(not path.is_absolute() and path.as_posix() == name and
                all(part not in ('', '.', '..') for part in name.split('/')) and '\\' not in name,
                f'invalid graph: unsafe source name: {name}')
        require(isinstance(digest, str) and re.fullmatch(r'[0-9a-f]{64}', digest) is not None,
                f'invalid graph: source digest must be lowercase SHA-256: {name}')

    node_kinds = {'marker', 'declaration', 'schema', 'document', 'external_dialect',
                  'alias', 'invariant', 'prose', 'check'}
    for key, node in graph['nodes'].items():
        require(isinstance(key, str) and bool(key), 'invalid graph: node IDs must be nonempty strings')
        require(isinstance(node, dict) and isinstance(node.get('kind'), str)
                and node['kind'] in node_kinds,
                f'invalid graph: node must be an object with a recognized kind: {key}')

    edge_fields = {'source', 'kind', 'target', 'detail'}
    edge_kinds = {'defined_by', 'ref', 'declares_schema', 'binds', 'depends_on',
                  'constrains', 'explained_by', 'check_source'}
    seen = set()
    for edge in graph['edges']:
        require(isinstance(edge, dict) and set(edge) == edge_fields,
                'invalid graph: edge must have exact source/kind/target/detail fields')
        require(all(isinstance(edge[field], str) for field in edge_fields),
                'invalid graph: edge fields must be strings')
        require(edge['kind'] in edge_kinds, f"invalid graph: unknown edge kind: {edge['kind']}")
        identity = (edge['source'], edge['kind'], edge['target'], edge['detail'])
        require(identity not in seen, 'invalid graph: duplicate edge')
        seen.add(identity)
        require(edge['source'] in graph['nodes'] and edge['target'] in graph['nodes'],
                'invalid graph: dangling edge')


def explain(graph, key):
    validate_graph_envelope(graph)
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
    validate_graph_envelope(graph)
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


class Apertures:
    """Task projections over a local snapshot already readable by the caller."""

    purposes = ('orient', 'implement', 'review', 'verify')

    def __init__(self, graph):
        validate_graph_envelope(graph)
        self.nodes = graph['nodes']
        self.snapshot = hashlib.sha256(json.dumps(graph, sort_keys=True,
                                       separators=(',', ':')).encode()).hexdigest()
        self.files = {}
        self.groups = defaultdict(set)
        self.rules = defaultdict(set)
        self.subjects = {}
        self.sources = defaultdict(dict)
        self.forward = defaultdict(set)
        self.backward = defaultdict(set)
        for edge in graph['edges']:
            a, kind, b = edge['source'], edge['kind'], edge['target']
            if kind == 'defined_by':
                self.files[a] = b
                self.groups[b].add(a)
            elif kind == 'constrains':
                self.rules[b].add(a)
                self.subjects[a] = b
            elif kind in ('explained_by', 'check_source'):
                self.sources[a][kind] = b
        for edge in graph['edges']:
            kind = edge['kind']
            if kind not in ('depends_on', 'declares_schema', 'binds', 'ref'):
                continue
            a, b = self.canonical(edge['source']), self.canonical(edge['target'])
            if a != b:
                self.forward[a].add((kind, b))
                self.backward[b].add((kind, a))

    def canonical(self, key):
        file = self.files.get(key, key)
        names = self.groups.get(file, ())
        return min(names, key=lambda i: (self.nodes[i]['kind'] != 'declaration',
                                         i.startswith('https://'), i), default=file)

    def view(self, key, purpose, depth=1):
        require(purpose in self.purposes, 'unknown purpose')
        require(type(depth) is int and 0 <= depth <= 8, 'depth must be 0..8')
        focus = self.subjects.get(key)
        start = self.canonical(focus or key)
        require(start in self.nodes and self.nodes[start]['kind'] in ('declaration', 'marker'),
                f'expected a registered subject or invariant: {key}')
        reverse = purpose in ('review', 'verify')
        adjacency = self.backward if reverse else self.forward
        queue = deque([(start, 0)])
        distance = {start: 0}
        subjects, links, boundary, checks = {}, [], set(), set()
        while queue:
            current, level = queue.popleft()
            info = self.nodes[current]
            entry = {'distance': level, **info}
            file = self.files.get(current)
            if file:
                entry['file'] = file
            names = self.groups.get(file, {current})
            rules = sorted({r for name in names for r in self.rules.get(name, ())})
            entry['rules'] = {}
            for rid in rules:
                rule = self.nodes[rid]
                selected = (current == start and (not focus or key == rid))
                if purpose == 'implement' and selected:
                    entry['rules'][rid] = {**rule, **self.sources[rid]}
                elif purpose == 'verify':
                    entry['rules'][rid] = self.sources[rid]['check_source']
                else:
                    entry['rules'][rid] = rule['meaning']
                if reverse or (purpose == 'implement' and selected):
                    checks.add(self.sources[rid]['check_source'])
            subjects[current] = entry
            for kind, other in sorted(adjacency.get(current, ())):
                if level == depth and other not in distance:
                    boundary.add(current)
                    continue
                links.append({'source': other if reverse else current, 'kind': kind,
                              'target': current if reverse else other})
                if other not in distance:
                    distance[other] = level + 1
                    queue.append((other, level + 1))
        return {'snapshot': self.snapshot, 'requested': key, 'subject': start,
                'purpose': purpose, 'depth': depth, 'subjects': subjects, 'links': links,
                'expand_from': sorted(boundary), 'checks': sorted(checks),
                'coverage': {'direction': 'dependents' if reverse else 'dependencies',
                             'truncated': bool(boundary),
                             'without_declared_rules': sorted(k for k, v in subjects.items()
                                                              if not v['rules']),
                             'external_consumers': 'unknown', 'check_results': 'unassessed'}}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument('--impact', help='exact registry ID, invariant ID or repository path')
    mode.add_argument('--explain', help='show declared rules and immediate dependencies')
    mode.add_argument('--json', action='store_true', help='emit the full graph')
    mode.add_argument('--aperture', choices=Apertures.purposes, help='local task-focused projection')
    cli.add_argument('--subject', help='registry ID, schema path, URI or invariant ID')
    cli.add_argument('--depth', type=int, help='relationship hops, 0..8 (default 1)')
    args = cli.parse_args()
    if bool(args.aperture) != bool(args.subject) or (args.depth is not None and not args.aperture):
        cli.error('--aperture and --subject must be used together; --depth requires both')
    graph = build()
    result = {'nodes': Counter(x['kind'] for x in graph['nodes'].values()),
              'edges': Counter(x['kind'] for x in graph['edges'])}
    if args.aperture:
        result = Apertures(graph).view(args.subject, args.aperture, 1 if args.depth is None else args.depth)
    elif args.impact:
        result = impact(graph, args.impact)
    elif args.explain:
        result = explain(graph, args.explain)
    elif args.json:
        result = graph
    print(json.dumps(result, sort_keys=True, indent=2))
