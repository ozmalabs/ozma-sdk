# SPDX-License-Identifier: MIT
"""Offline structural checks for explicit, versioned rationale records.

This module does not discover relationships from prose, names, paths, or links.
Only the record IDs and references supplied in the input are considered.
"""
from __future__ import annotations

import json
from typing import Any


DOCUMENT_SCHEMA = 'org.ozma.sdk-rationale/1'
RECORD_KINDS = {'principle', 'decision'}


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON member: {key}')
        result[key] = value
    return result


def _reject_constant(token: str) -> None:
    raise ValueError(f'invalid JSON constant: {token}')


def parse_document(text: str) -> dict[str, Any]:
    """Parse JSON while rejecting duplicate members at every nesting level."""
    if not isinstance(text, str):
        raise ValueError('document must be JSON text')
    try:
        value = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError(f'invalid rationale JSON: {exc}') from exc
    if not isinstance(value, dict):
        raise ValueError('document must be an object')
    return value


def _identifier(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{where} must be a nonblank string identifier')
    return value


def _id_list(value: Any, where: str) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f'{where} must be an array')
    result = [_identifier(item, f'{where} entry') for item in value]
    if len(set(result)) != len(result):
        raise ValueError(f'{where} contains duplicate identifiers')
    return result


def check_rationale(document: dict[str, Any]) -> dict[str, list[str]]:
    """Validate explicit rationale links and report absent rationale/orphan drafts.

    Document shape::

        {"schema":"org.ozma.sdk-rationale/1", "drafts":["draft-id"],
         "records":[{"id":"decision-id", "kind":"decision", "version":1,
                     "rationale":"...", "references":["draft-id"],
                     "supersedes":["older-record-id"]}]}

    ``rationale`` may be absent, null, or blank; those records are reported.
    ``supersedes`` is optional and always means literal record IDs. No
    relationships are inferred from other fields.
    """
    if not isinstance(document, dict):
        raise ValueError('document must be an object')
    if set(document) != {'schema', 'drafts', 'records'}:
        raise ValueError('document must contain exactly schema, drafts, and records')
    if document['schema'] != DOCUMENT_SCHEMA:
        raise ValueError(f'unsupported rationale schema: expected {DOCUMENT_SCHEMA}')

    drafts = _id_list(document['drafts'], 'drafts')
    draft_ids = set(drafts)
    raw_records = document['records']
    if not isinstance(raw_records, list):
        raise ValueError('records must be an array')

    records: dict[str, dict[str, Any]] = {}
    missing_rationale: list[str] = []
    referenced_drafts: set[str] = set()
    for index, raw in enumerate(raw_records):
        where = f'records[{index}]'
        if not isinstance(raw, dict):
            raise ValueError(f'{where} must be an object')
        allowed = {'id', 'kind', 'version', 'rationale', 'references', 'supersedes'}
        required = {'id', 'kind', 'version', 'references'}
        if not required <= set(raw) or not set(raw) <= allowed:
            raise ValueError(f'{where} must contain id, kind, version, references and only recognized fields')
        record_id = _identifier(raw['id'], f'{where}.id')
        if record_id in records:
            raise ValueError(f'duplicate record ID: {record_id}')
        if not isinstance(raw['kind'], str) or raw['kind'] not in RECORD_KINDS:
            raise ValueError(f'{where}.kind must be principle or decision')
        if type(raw['version']) is not int or raw['version'] < 1:
            raise ValueError(f'{where}.version must be a positive integer')
        references = _id_list(raw['references'], f'{where}.references')
        for reference in references:
            if reference not in draft_ids:
                raise ValueError(f'{where} has dangling draft reference: {reference}')
            referenced_drafts.add(reference)
        supersedes = _id_list(raw.get('supersedes', []), f'{where}.supersedes')
        rationale = raw.get('rationale')
        if rationale is not None and not isinstance(rationale, str):
            raise ValueError(f'{where}.rationale must be a string or null')
        if rationale is None or not rationale.strip():
            missing_rationale.append(record_id)
        records[record_id] = {'supersedes': supersedes}

    for record_id, record in records.items():
        for previous in record['supersedes']:
            if previous not in records:
                raise ValueError(f'{record_id} has dangling supersession: {previous}')

    # Iterative three-color DFS avoids recursion limits on long histories.
    state: dict[str, int] = {}
    for start in records:
        if state.get(start, 0) == 2:
            continue
        stack: list[tuple[str, bool]] = [(start, False)]
        while stack:
            current, leaving = stack.pop()
            if leaving:
                state[current] = 2
                continue
            color = state.get(current, 0)
            if color == 1:
                raise ValueError(f'cyclic supersession involving: {current}')
            if color == 2:
                continue
            state[current] = 1
            stack.append((current, True))
            for previous in reversed(records[current]['supersedes']):
                predecessor_color = state.get(previous, 0)
                if predecessor_color == 1:
                    raise ValueError(f'cyclic supersession involving: {previous}')
                if predecessor_color == 0:
                    stack.append((previous, False))

    return {
        'missing_rationale': missing_rationale,
        'unreferenced_drafts': [draft for draft in drafts if draft not in referenced_drafts],
    }


def analyze_json(text: str) -> dict[str, list[str]]:
    """Parse and check a document supplied as JSON text."""
    return check_rationale(parse_document(text))
