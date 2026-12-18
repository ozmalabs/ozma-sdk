# SPDX-License-Identifier: MIT
"""Validate explicit ledger-to-prose anchors without inferring relationships."""
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
FORMAT = 'org.ozma.sdk-prose-anchors/1'
ANCHOR_RULES = {'resource.observation', 'resource.event'}
ANCHOR_FIELDS = {'rule_id', 'path', 'heading', 'start_line', 'end_line', 'sha256'}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON member: {key}')
        result[key] = value
    return result


def _read_json(path):
    try:
        return json.loads(path.read_text(), object_pairs_hook=_unique)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f'invalid JSON source {path}: {exc}') from exc


def _heading_lines(lines):
    headings = []
    fence = None
    for number, raw in enumerate(lines, 1):
        text = raw.decode('utf-8').rstrip('\r\n')
        if fence is not None:
            close = re.match(r'^ {0,3}(`+|~+)[ \t]*$', text)
            if close and close.group(1)[0] == fence[0] and len(close.group(1)) >= len(fence):
                fence = None
            continue
        opening = re.match(r'^ {0,3}(`{3,}|~{3,})(.*)$', text)
        if opening:
            fence = opening.group(1)
            continue
        heading = re.match(r'^ {0,3}(#{1,6})(?:[ \t]+|$)(.*)$', text)
        if heading:
            title = re.sub(r'[ \t]+#+[ \t]*$', '', heading.group(2)).strip()
            headings.append((number, len(heading.group(1)), title))
    if fence is not None:
        raise ValueError('unterminated fenced code block')
    return headings


def _validate_anchor(root, rule, anchor):
    if anchor['path'] != rule.get('prose'):
        raise ValueError(f'{anchor["rule_id"]}: prose path does not match ledger citation')
    source = (root / anchor['path']).resolve()
    if not source.is_relative_to(root.resolve()) or not source.is_file():
        raise ValueError(f'{anchor["rule_id"]}: invalid prose path')
    try:
        raw = source.read_bytes()
        lines = raw.splitlines(keepends=True)
        headings = _heading_lines(lines)
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f'{anchor["rule_id"]}: unreadable prose source') from exc

    matches = [(number, level) for number, level, title in headings
               if level == 2 and title == anchor['heading']]
    if not matches:
        raise ValueError(f'{anchor["rule_id"]}: missing prose heading: {anchor["heading"]}')
    if len(matches) != 1:
        raise ValueError(f'{anchor["rule_id"]}: duplicate prose heading: {anchor["heading"]}')
    start, _ = matches[0]
    next_section = [number for number, level, _ in headings if number > start and level <= 2]
    end = min(next_section) - 1 if next_section else len(lines)
    if (type(anchor['start_line']) is not int or type(anchor['end_line']) is not int
            or anchor['start_line'] != start or anchor['end_line'] != end):
        raise ValueError(f'{anchor["rule_id"]}: prose section line range changed')
    section = lines[start - 1:end]
    if not any(line.decode('utf-8').strip() for line in section[1:]):
        raise ValueError(f'{anchor["rule_id"]}: empty prose section: {anchor["heading"]}')
    digest = hashlib.sha256(b''.join(section)).hexdigest()
    if anchor['sha256'] != digest:
        raise ValueError(f'{anchor["rule_id"]}: prose section digest mismatch')


def validate(root=ROOT, anchors_path=None):
    """Validate the two explicit resource enforcement prose anchors."""
    root = Path(root).resolve()
    anchors_path = Path(anchors_path) if anchors_path is not None else root / 'spec/meta/prose-anchors.json'
    anchors = _read_json(anchors_path)
    if not isinstance(anchors, dict) or set(anchors) != {'format', 'anchors'}:
        raise ValueError('invalid prose anchor index envelope')
    if anchors['format'] != FORMAT or not isinstance(anchors['anchors'], list):
        raise ValueError('invalid prose anchor index format')

    ledger = _read_json(root / 'spec/meta/invariants.json')
    rules = ledger.get('rules') if isinstance(ledger, dict) else None
    if (not isinstance(rules, list) or set(ledger) != {'version', 'rules'}
            or type(ledger['version']) is not int or ledger['version'] != 1):
        raise ValueError('invalid invariant ledger for prose anchors')
    rule_map = {}
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get('id'), str) or not rule['id'].strip():
            raise ValueError('invalid ledger rule ID')
        if rule['id'] in rule_map:
            raise ValueError(f'duplicate ledger rule: {rule["id"]}')
        rule_map[rule['id']] = rule

    by_id = {}
    for anchor in anchors['anchors']:
        if not isinstance(anchor, dict) or set(anchor) != ANCHOR_FIELDS:
            raise ValueError('invalid prose anchor record fields')
        rule_id = anchor['rule_id']
        if not isinstance(rule_id, str) or rule_id not in ANCHOR_RULES:
            raise ValueError(f'unexpected prose anchor rule: {rule_id!r}')
        if rule_id in by_id:
            raise ValueError(f'duplicate prose anchor rule: {rule_id}')
        if (not isinstance(anchor['path'], str) or not isinstance(anchor['heading'], str)
                or not anchor['heading'].strip()):
            raise ValueError(f'{rule_id}: invalid prose path or heading')
        if (type(anchor['start_line']) is not int or type(anchor['end_line']) is not int
                or anchor['start_line'] < 1 or anchor['end_line'] < anchor['start_line']):
            raise ValueError(f'{rule_id}: invalid prose line range')
        if not isinstance(anchor['sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', anchor['sha256']):
            raise ValueError(f'{rule_id}: invalid section SHA-256')
        if rule_id not in rule_map:
            raise ValueError(f'{rule_id}: missing ledger rule')
        _validate_anchor(root, rule_map[rule_id], anchor)
        by_id[rule_id] = anchor

    if set(by_id) != ANCHOR_RULES:
        missing = sorted(ANCHOR_RULES - set(by_id))
        raise ValueError(f'missing prose anchor rules: {missing}')
    return anchors
