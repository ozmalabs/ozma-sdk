# SPDX-License-Identifier: MIT
"""Deterministic offline JSON report joining graph rules to rationale anchors."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import sdk_graph
import sdk_prose_anchors
import sdk_rationale
import sdk_rationale_anchors


ROOT = Path(__file__).resolve().parents[1]
FORMAT = 'org.ozma.sdk-rationale-report/1'


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_report(root: Path | str = ROOT) -> dict[str, Any]:
    """Build a report from one graph snapshot and validated explicit mappings."""
    root = Path(root).resolve()
    rationale_path = root / 'spec/meta/rationale.json'
    anchor_path = root / 'spec/meta/prose-anchors.json'
    try:
        rationale_digest = _digest(rationale_path)
        anchor_digest = _digest(anchor_path)
        rationale_document = sdk_rationale.parse_document(rationale_path.read_text(encoding='utf-8'))
        graph = sdk_graph.build(root)
        joined = sdk_rationale_anchors.validate(root)
        prose_anchors = sdk_prose_anchors.validate(root)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f'rationale report input validation failed: {exc}') from exc

    for source, expected in graph['sources'].items():
        path = root / source
        try:
            actual = _digest(path)
        except OSError as exc:
            raise ValueError(f'graph source became unavailable: {source}') from exc
        if actual != expected:
            raise ValueError(f'graph source changed during report assembly: {source}')

    records = {row['id']: row for row in rationale_document['rationale']['records']}
    mappings = joined['mappings']
    anchors = {row['rule_id']: row for row in prose_anchors['anchors']}
    graph_invariants = {
        key for key, node in graph['nodes'].items() if node.get('kind') == 'invariant'
    }
    mapped_invariants: set[str] = set()
    report_records = []
    for mapping in mappings:
        rule_id = mapping['rule_id']
        invariant_key = f'invariant:{rule_id}'
        source_edges = [edge for edge in graph['edges']
                        if edge['source'] == invariant_key and edge['kind'] == 'explained_by']
        anchor = anchors.get(rule_id)
        if invariant_key not in graph_invariants or anchor is None:
            raise ValueError(f'inconsistent rationale mapping for invariant: {rule_id}')
        if (len(source_edges) != 1 or source_edges[0]['target'] != mapping['path']
                or source_edges[0]['detail'] != ''):
            raise ValueError(f'inconsistent explained_by edge for invariant: {rule_id}')
        record = records[mapping['record_id']]
        mapped_invariants.add(invariant_key)
        report_records.append({
            'id': record['id'],
            'kind': record['kind'],
            'version': record['version'],
            'rationale': record.get('rationale'),
            'supersedes': record.get('supersedes', []),
            'references': record['references'],
            'rule_id': rule_id,
            'draft_path': mapping['path'],
            'anchor': {
                'start_line': anchor['start_line'],
                'end_line': anchor['end_line'],
                'sha256': anchor['sha256'],
            },
        })

    report_records.sort(key=lambda row: (row['rule_id'], row['id']))
    unmapped = sorted(graph_invariants - mapped_invariants)
    if _digest(rationale_path) != rationale_digest or _digest(anchor_path) != anchor_digest:
        raise ValueError('rationale report input changed during validation')
    return {
        'format': FORMAT,
        'graph_version': graph['version'],
        'records': report_records,
        'missing_rationale': joined['missing_rationale'],
        'orphan_declared_drafts': joined['unreferenced_drafts'],
        'unmapped_invariants': unmapped,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT, help='SDK checkout root')
    args = parser.parse_args(argv)
    try:
        result = build_report(args.root)
    except (OSError, ValueError) as exc:
        result = {'error': str(exc)}
        status = 2
    else:
        status = 0
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return status


if __name__ == '__main__':
    raise SystemExit(main())
