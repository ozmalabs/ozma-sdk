# SPDX-License-Identifier: MIT
"""Deterministic offline structural diff for two SDK graph v1 snapshots."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import sdk_graph


FORMAT = 'org.ozma.sdk-snapshot-diff/1'
EDGE_FIELDS = ('source', 'kind', 'target', 'detail')


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f'non-JSON numeric constant: {value}')


def parse_snapshot(text: str, label: str = 'snapshot') -> dict[str, Any]:
    """Parse one supplied snapshot, rejecting duplicate keys and invalid graph v1."""
    if not isinstance(text, str):
        raise ValueError(f'{label} must be JSON text')
    try:
        graph = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (RecursionError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise ValueError(f'invalid {label} JSON: {exc}') from exc
    try:
        sdk_graph.validate_graph(graph)
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError(f'invalid {label} graph: {exc}') from exc
    return graph


def _json_key(value: Any) -> str:
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(',', ':'))


def _edge_tuple(edge: dict[str, str]) -> tuple[str, str, str, str]:
    return tuple(edge[field] for field in EDGE_FIELDS)  # type: ignore[return-value]


def _edges(graph: dict[str, Any]) -> dict[tuple[str, str, str, str], dict[str, str]]:
    return {_edge_tuple(edge): edge for edge in graph['edges']}


def diff_snapshots(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Diff two validated graph objects without changing either input."""
    try:
        sdk_graph.validate_graph(old)
        sdk_graph.validate_graph(new)
        for graph in (old, new):
            _json_key(graph)
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError(f'invalid graph snapshot: {exc}') from exc

    old_nodes, new_nodes = old['nodes'], new['nodes']
    old_ids, new_ids = set(old_nodes), set(new_nodes)
    removed_ids, added_ids = old_ids - new_ids, new_ids - old_ids
    common_ids = old_ids & new_ids
    changed_ids = {key for key in common_ids if _json_key(old_nodes[key]) != _json_key(new_nodes[key])}

    old_edges, new_edges = _edges(old), _edges(new)
    removed_edge_ids = set(old_edges) - set(new_edges)
    added_edge_ids = set(new_edges) - set(old_edges)

    old_sources, new_sources = old['sources'], new['sources']
    old_source_ids, new_source_ids = set(old_sources), set(new_sources)
    source_changes = sorted([
        {'path': key, 'old': old_sources[key], 'new': new_sources[key]}
        for key in old_source_ids & new_source_ids if old_sources[key] != new_sources[key]
    ], key=lambda row: row['path'])

    removed_nodes = [
        {'id': key, 'node': copy.deepcopy(old_nodes[key]),
         'incoming_edges': [dict(zip(EDGE_FIELDS, edge)) for edge in sorted(old_edges) if edge[2] == key]}
        for key in sorted(removed_ids)
    ]
    added_nodes = [
        {'id': key, 'node': copy.deepcopy(new_nodes[key])}
        for key in sorted(added_ids)
    ]
    changed_nodes = [
        {'id': key, 'old': copy.deepcopy(old_nodes[key]), 'new': copy.deepcopy(new_nodes[key])}
        for key in sorted(changed_ids)
    ]

    invariant_ids = {
        key for key in old_ids | new_ids
        if (key in old_nodes and old_nodes[key].get('kind') == 'invariant')
        or (key in new_nodes and new_nodes[key].get('kind') == 'invariant')
    }
    invariant_review = []
    for key in sorted(invariant_ids):
        old_node, new_node = old_nodes.get(key), new_nodes.get(key)
        old_related = sorted(
            (source, kind, target, detail) for source, kind, target, detail in old_edges
            if source == key or target == key
        )
        new_related = sorted(
            (source, kind, target, detail) for source, kind, target, detail in new_edges
            if source == key or target == key
        )
        node_changed = (old_node is None or new_node is None or
                        _json_key(old_node) != _json_key(new_node))
        if node_changed or old_related != new_related:
            change = 'added' if old_node is None else 'removed' if new_node is None else 'changed'
            invariant_review.append({
                'invariant': key,
                'change': change,
                'old': copy.deepcopy(old_node),
                'new': copy.deepcopy(new_node),
                'old_edges': [dict(zip(EDGE_FIELDS, edge)) for edge in old_related],
                'new_edges': [dict(zip(EDGE_FIELDS, edge)) for edge in new_related],
                'review_required': True,
            })

    return {
        'format': FORMAT,
        'compatibility': 'not assessed',
        'nodes': {
            'removed': removed_nodes,
            'added': added_nodes,
            'changed': changed_nodes,
        },
        'edges': {
            'removed': [dict(zip(EDGE_FIELDS, edge)) for edge in sorted(removed_edge_ids)],
            'added': [dict(zip(EDGE_FIELDS, edge)) for edge in sorted(added_edge_ids)],
        },
        'sources': {
            'removed': [{'path': key, 'sha256': old_sources[key]} for key in sorted(old_source_ids - new_source_ids)],
            'added': [{'path': key, 'sha256': new_sources[key]} for key in sorted(new_source_ids - old_source_ids)],
            'changed': source_changes,
        },
        'invariant_review': invariant_review,
        'review_required': bool(removed_ids or added_ids or changed_ids or removed_edge_ids
                                or added_edge_ids or old_sources != new_sources),
    }


def diff_json(old_text: str, new_text: str) -> dict[str, Any]:
    """Parse, validate, and diff two JSON graph snapshots."""
    result = diff_snapshots(parse_snapshot(old_text, 'old snapshot'),
                            parse_snapshot(new_text, 'new snapshot'))
    result['input_utf8_sha256'] = {label: hashlib.sha256(text.encode('utf-8')).hexdigest()
                                   for label, text in [('old', old_text), ('new', new_text)]}
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('old_snapshot', type=Path)
    parser.add_argument('new_snapshot', type=Path)
    args = parser.parse_args(argv)
    try:
        result = diff_json(args.old_snapshot.read_bytes().decode('utf-8'),
                           args.new_snapshot.read_bytes().decode('utf-8'))
    except (OSError, ValueError, RecursionError) as exc:
        result = {'error': str(exc)}
        status = 2
    else:
        status = 0
    print(json.dumps(result, allow_nan=False, sort_keys=True, indent=2))
    return status


if __name__ == '__main__':
    raise SystemExit(main())
