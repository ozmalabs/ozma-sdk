# SPDX-License-Identifier: MIT
"""Reference validation and controller projection for C3 live app identity."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator


SCHEMAS = Path(__file__).resolve().parents[1] / 'spec/schemas/display'
IDENTITY_SCHEMA = json.loads((SCHEMAS / 'application-identity-draft-1.schema.json').read_text())
GRAPH_SCHEMA = json.loads((SCHEMAS / 'application-graph-v1.schema.json').read_text())
IDENTITY_FIELDS = ('instance', 'window', 'presentation_binding')


def instance_key(instance):
    host = instance['host']
    return (instance['app_id'], host['scope'], host['resource_id'], instance['instance_id'])


def binding_key(binding):
    return (*instance_key(binding['window']['instance']), binding['binding_id'])


def validate_identity(graph, identity):
    """Check a companion against the v1 graph from the same frame or snapshot."""
    Draft202012Validator(GRAPH_SCHEMA).validate(graph)
    Draft202012Validator(IDENTITY_SCHEMA).validate(identity)
    if identity['graph_revision'] != graph['revision']:
        raise ValueError('Identity companion is for a different graph revision.')
    nodes = {node['id']: node for node in graph['nodes']}
    rows = {row['node_id']: row for row in identity['nodes']}
    if len(nodes) != len(graph['nodes']) or len(rows) != len(identity['nodes']):
        raise ValueError('Duplicate graph node or companion node reference.')

    instances = set()
    windows = set()
    bindings = set()
    for node_id, row in rows.items():
        node = nodes.get(node_id)
        if node is None:
            raise ValueError('Identity companion references an unknown graph node.')
        if 'instance' in row:
            if node['kind'] != 'application':
                raise ValueError('Instance identity requires an application node.')
            key = instance_key(row['instance'])
            if key in instances:
                raise ValueError('Duplicate instance identity.')
            instances.add(key)
            continue
        window = row['window']
        instance = window['instance']
        parent = rows.get(node.get('parent_id'), {})
        if (node['kind'] != 'window' or parent.get('instance') != instance
                or node.get('application_id') != instance['app_id']
                or node.get('window_id') != window['window_id']):
            raise ValueError('Window identity does not match its graph node or parent instance.')
        key = (*instance_key(instance), window['window_id'])
        if key in windows:
            raise ValueError('Duplicate logical window within an instance.')
        windows.add(key)
        binding = row.get('presentation_binding')
        if binding is None:
            continue
        if binding['window'] != window or binding['display_id'] != node.get('display_id'):
            raise ValueError('Presentation binding does not match the graph window and display.')
        key = binding_key(binding)
        if key in bindings:
            raise ValueError('Duplicate presentation binding ID within an instance.')
        bindings.add(key)


def project_controller_graph(source):
    """Split the experimental runtime projection into v1 graph and optional companion."""
    nodes = []
    identity_nodes = []
    for node in source['nodes']:
        identity_fields = {name: node[name] for name in IDENTITY_FIELDS if name in node}
        nodes.append({name: value for name, value in node.items() if name not in IDENTITY_FIELDS})
        if identity_fields:
            identity_nodes.append({'node_id': node['id'], **identity_fields})
    graph = {**source, 'nodes': nodes}
    if not identity_nodes:
        Draft202012Validator(GRAPH_SCHEMA).validate(graph)
        return graph, None
    identity = {'schema': 'org.ozma.application-identity/1', 'graph_revision': graph['revision'],
                'nodes': identity_nodes}
    validate_identity(graph, identity)
    return graph, identity


def check_binding_registration(binding, *, current, retired_keys):
    """Check ID reuse with authoritative current binding and retirement state.

    A registry must check and record a registration atomically. This helper
    neither mutates the registry nor authenticates the host or receiver.
    """
    Draft202012Validator({'$defs': IDENTITY_SCHEMA['$defs'], '$ref': '#/$defs/binding'}).validate(binding)
    key = binding_key(binding)
    if key in retired_keys or (key in current and current[key] != binding):
        raise ValueError('Binding ID already used; use a new ID.')
