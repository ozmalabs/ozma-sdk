# SPDX-License-Identifier: MIT
"""Join explicit rationale records and draft paths to validated prose anchors."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import sdk_prose_anchors
import sdk_rationale


ROOT = Path(__file__).resolve().parents[1]
FORMAT = 'org.ozma.sdk-rationale-anchors/1'
# Both rules cite the same section. Path and digest alone cannot distinguish
# them. Keep the reviewed associations independent of the submitted mapping.
REVIEWED_PAIRS = frozenset({
    ('rationale.resource.observation', 'resource.observation'),
    ('rationale.resource.event', 'resource.event'),
})


def validate(root: Path | str = ROOT, rationale_path: Path | str | None = None) -> dict[str, Any]:
    """Validate the rationale inventory and its exact mapping to prose anchors.

    Mapping is entirely explicit: a rationale record ID maps to one invariant
    rule ID and one declared draft ID, whose path must equal the validated
    anchor path. Names, prose links, and similar text are never consulted to
    make or repair a mapping.
    """
    root = Path(root).resolve()
    rationale_path = Path(rationale_path) if rationale_path is not None else root / 'spec/meta/rationale.json'
    try:
        document = sdk_rationale.parse_document(rationale_path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f'invalid rationale anchor source {rationale_path}: {exc}') from exc
    if not isinstance(document, dict) or set(document) != {
            'format', 'rationale', 'draft_inventory', 'mappings'}:
        raise ValueError('invalid rationale anchor envelope')
    if document['format'] != FORMAT:
        raise ValueError(f'unsupported rationale anchor format: expected {FORMAT}')

    analysis = sdk_rationale.check_rationale(document['rationale'])
    rationale_doc = document['rationale']
    raw_drafts = document['draft_inventory']
    if not isinstance(raw_drafts, list):
        raise ValueError('draft_inventory must be an array')
    drafts: dict[str, str] = {}
    paths: set[str] = set()
    for index, draft in enumerate(raw_drafts):
        if not isinstance(draft, dict) or set(draft) != {'id', 'path'}:
            raise ValueError(f'draft_inventory[{index}] must contain exactly id and path')
        draft_id, path = draft['id'], draft['path']
        if not isinstance(draft_id, str) or not draft_id.strip():
            raise ValueError(f'draft_inventory[{index}].id must be nonblank')
        if draft_id in drafts:
            raise ValueError(f'duplicate draft inventory ID: {draft_id}')
        if not isinstance(path, str) or not path.strip() or Path(path).is_absolute():
            raise ValueError(f'draft_inventory[{index}].path must be a relative path')
        if path in paths:
            raise ValueError(f'duplicate draft inventory path: {path}')
        drafts[draft_id] = path
        paths.add(path)
    if (not isinstance(rationale_doc, dict) or not isinstance(rationale_doc.get('drafts'), list)
            or set(rationale_doc['drafts']) != set(drafts)
            or len(rationale_doc['drafts']) != len(drafts)):
        raise ValueError('rationale draft IDs do not match the declared draft inventory')

    anchors_doc = sdk_prose_anchors.validate(root)
    anchors = {row['rule_id']: row for row in anchors_doc['anchors']}
    records = rationale_doc['records']
    record_by_id = {row['id']: row for row in records}
    raw_mappings = document['mappings']
    if not isinstance(raw_mappings, list):
        raise ValueError('mappings must be an array')

    mapped_records: set[str] = set()
    mapped_rules: set[str] = set()
    result_mappings = []
    for index, mapping in enumerate(raw_mappings):
        if not isinstance(mapping, dict) or set(mapping) != {'record_id', 'rule_id', 'draft_id'}:
            raise ValueError(f'mappings[{index}] must contain exactly record_id, rule_id, and draft_id')
        record_id, rule_id, draft_id = (mapping[key] for key in ('record_id', 'rule_id', 'draft_id'))
        if not all(isinstance(value, str) and value.strip()
                   for value in (record_id, rule_id, draft_id)):
            raise ValueError(f'mappings[{index}] identifiers must be nonblank strings')
        if record_id in mapped_records or rule_id in mapped_rules:
            raise ValueError(f'duplicate rationale mapping: {record_id} / {rule_id}')
        if record_id not in record_by_id:
            raise ValueError(f'dangling rationale record mapping: {record_id}')
        if rule_id not in anchors:
            raise ValueError(f'dangling prose rule mapping: {rule_id}')
        if draft_id not in drafts:
            raise ValueError(f'dangling draft mapping: {draft_id}')
        record = record_by_id[record_id]
        if draft_id not in record['references']:
            raise ValueError(f'{record_id} does not explicitly reference mapped draft {draft_id}')
        path = drafts[draft_id]
        if path != anchors[rule_id]['path']:
            raise ValueError(f'{rule_id}: mapped draft path does not match validated prose anchor')
        mapped_records.add(record_id)
        mapped_rules.add(rule_id)
        result_mappings.append({'record_id': record_id, 'rule_id': rule_id,
                                'draft_id': draft_id, 'path': path})

    if mapped_rules != set(anchors):
        missing = sorted(set(anchors) - mapped_rules)
        extra = sorted(mapped_rules - set(anchors))
        raise ValueError(f'incomplete rationale anchor mappings; missing={missing}, extra={extra}')
    if mapped_records != set(record_by_id):
        missing = sorted(set(record_by_id) - mapped_records)
        extra = sorted(mapped_records - set(record_by_id))
        raise ValueError(f'incomplete rationale record mappings; missing={missing}, extra={extra}')

    if {(row['record_id'], row['rule_id']) for row in result_mappings} != REVIEWED_PAIRS:
        raise ValueError('rationale associations differ from reviewed rule pairs')
    return {'mappings': result_mappings, **analysis}
