# SPDX-License-Identifier: MIT
"""Portable validation and canonical hashing for delta workflow recipes."""

import hashlib
import json
from graphlib import TopologicalSorter

_SCHEMA = 'org.ozma.delta-workflow/1'


def validate(recipe):
    """Validate a workflow recipe and return its canonical SHA-256 digest."""
    if not isinstance(recipe, dict) or set(recipe) != {'schema', 'run', 'nodes'}:
        raise ValueError('invalid delta workflow recipe shape')
    if recipe['schema'] != _SCHEMA or not isinstance(recipe['run'], str) or not recipe['run']:
        raise ValueError('invalid delta workflow identity')
    nodes = recipe['nodes']
    if not isinstance(nodes, dict) or not nodes:
        raise ValueError('recipe must contain nodes')
    for name, node in nodes.items():
        if not isinstance(name, str) or not name or not isinstance(node, dict):
            raise ValueError('invalid workflow node')
        if set(node) != {'scope', 'parents', 'forward', 'compensate'}:
            raise ValueError('invalid workflow node shape')
        if any(not isinstance(node[key], str) or not node[key] for key in ('scope', 'forward', 'compensate')):
            raise ValueError('node fields must be nonempty strings')
        parents = node['parents']
        if not isinstance(parents, list) or any(not isinstance(p, str) or not p for p in parents):
            raise ValueError('invalid node parents')
        if len(set(parents)) != len(parents) or name in parents:
            raise ValueError('duplicate or self parent')
        if any(parent not in nodes for parent in parents):
            raise ValueError('unknown node parent')

    TopologicalSorter({name: node['parents'] for name, node in nodes.items()}).prepare()

    canonical = json.dumps(recipe, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def dependencies(recipe):
    """Return the workflow dependency map after validating the recipe."""
    validate(recipe)
    return {name: list(node['parents']) for name, node in recipe['nodes'].items()}
