# SPDX-License-Identifier: MIT
"""Strict offline comparison of versioned SDK consumer observations.

This checker compares supplied records with independently supplied expected
bindings. It establishes neither trust in an observer nor approval or
qualification of a consumer.
"""
from __future__ import annotations

import json
import re
from typing import Any


FORMAT = 'org.ozma.sdk-consumer-observations/1'
CONSUMERS = ('studio', 'ozagia', 'ozmaos', 'controller')
BINDING_FIELDS = {
    'consumer', 'owner', 'owner_revision', 'sdk_revision', 'consumer_revision',
    'operation', 'direction', 'scope', 'target', 'artifact_digest',
}
EXPECTED_FIELDS = BINDING_FIELDS | {'expires_at_ms', 'max_age_ms'}
OBSERVATION_FIELDS = BINDING_FIELDS | {
    'status', 'observed_at_ms', 'expires_at_ms', 'max_age_ms',
}
MAX_SAFE_INTEGER = 9007199254740991
DIGEST = re.compile(r'^[a-f0-9]{64}$')


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f'non-JSON numeric constant: {value}')


def parse_observations(text: str) -> dict[str, Any]:
    """Parse the exact versioned envelope, rejecting duplicate keys anywhere."""
    if not isinstance(text, str):
        raise ValueError('observation input must be JSON text')
    try:
        value = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (RecursionError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise ValueError(f'invalid consumer observation JSON: {exc}') from exc
    if not isinstance(value, dict) or set(value) != {'format', 'observations'}:
        raise ValueError('observation envelope must contain exactly format and observations')
    if value['format'] != FORMAT:
        raise ValueError(f'unsupported observation format: expected {FORMAT}')
    if not isinstance(value['observations'], list):
        raise ValueError('observations must be an array')
    return value


def _nonblank(value: Any, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label} must be a nonblank string')


def _validate_expected(expected: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(expected, list):
        raise ValueError('expected bindings must be an array')
    rows = {}
    for index, row in enumerate(expected):
        if not isinstance(row, dict) or set(row) != EXPECTED_FIELDS:
            raise ValueError(f'expected[{index}] must contain the exact binding fields')
        consumer = row['consumer']
        if consumer not in CONSUMERS:
            raise ValueError(f'unknown expected consumer: {consumer!r}')
        if consumer in rows:
            raise ValueError(f'duplicate expected consumer: {consumer}')
        for field in ('expires_at_ms', 'max_age_ms'):
            if type(row[field]) is not int or not 0 <= row[field] <= MAX_SAFE_INTEGER:
                raise ValueError(f'expected[{index}].{field} must be a bounded exact integer')
        for field in BINDING_FIELDS - {'consumer', 'artifact_digest'}:
            _nonblank(row[field], f'expected[{index}].{field}')
        if not isinstance(row['artifact_digest'], str) or DIGEST.fullmatch(row['artifact_digest']) is None:
            raise ValueError(f'expected[{index}].artifact_digest must be lowercase SHA-256')
        rows[consumer] = row
    if set(rows) != set(CONSUMERS):
        raise ValueError('expected bindings must define Studio, Ozagia, OzmaOS, and controller exactly once')
    return rows


def _validate_observation(row: Any, index: int) -> str:
    if not isinstance(row, dict) or set(row) != OBSERVATION_FIELDS:
        raise ValueError(f'observations[{index}] must contain the exact observation fields')
    consumer = row['consumer']
    if consumer not in CONSUMERS:
        raise ValueError(f'observations[{index}] has unknown consumer: {consumer!r}')
    for field in BINDING_FIELDS - {'consumer', 'artifact_digest'}:
        _nonblank(row[field], f'observations[{index}].{field}')
    if not isinstance(row['artifact_digest'], str) or DIGEST.fullmatch(row['artifact_digest']) is None:
        raise ValueError(f'observations[{index}].artifact_digest must be lowercase SHA-256')
    if row['status'] not in ('observed', 'skipped'):
        raise ValueError(f'observations[{index}].status must be observed or skipped')
    for field in ('observed_at_ms', 'expires_at_ms', 'max_age_ms'):
        value = row[field]
        if type(value) is not int or not 0 <= value <= MAX_SAFE_INTEGER:
            raise ValueError(f'observations[{index}].{field} must be a bounded exact integer')
    if row['expires_at_ms'] <= row['observed_at_ms']:
        raise ValueError(f'observations[{index}] expiry must follow observation time')
    return consumer


def compare(observation_document: dict[str, Any], expected: list[dict[str, Any]], *, now_ms: int) -> dict[str, Any]:
    """Compare supplied observations to independent bindings at exact ``now_ms``.

    Observation age equality is accepted (``age <= max_age_ms``). Expiry
    equality is expired (``now_ms < expires_at_ms``). Missing and skipped rows
    are reported as such and never produce a match. Each freshness limit is
    the tighter of the independent expectation and the observation.
    """
    if type(now_ms) is not int or not 0 <= now_ms <= MAX_SAFE_INTEGER:
        raise ValueError('now_ms must be a bounded exact integer')
    if (not isinstance(observation_document, dict)
            or set(observation_document) != {'format', 'observations'}
            or observation_document['format'] != FORMAT
            or not isinstance(observation_document['observations'], list)):
        raise ValueError('invalid consumer observation document')
    expected_by_consumer = _validate_expected(expected)
    observed_by_consumer = {}
    for index, row in enumerate(observation_document['observations']):
        consumer = _validate_observation(row, index)
        if consumer in observed_by_consumer:
            raise ValueError(f'ambiguous duplicate observation for consumer: {consumer}')
        observed_by_consumer[consumer] = row

    results = []
    for consumer in CONSUMERS:
        expected_row = expected_by_consumer[consumer]
        observation = observed_by_consumer.get(consumer)
        if observation is None:
            results.append({'consumer': consumer, 'state': 'missing', 'mismatches': [],
                            'reason': 'No observation supplied.'})
            continue
        if observation['status'] == 'skipped':
            results.append({'consumer': consumer, 'state': 'skipped', 'mismatches': [],
                            'reason': 'Consumer observation was skipped.'})
            continue

        mismatches = [field for field in sorted(BINDING_FIELDS)
                      if observation[field] != expected_row[field]]
        age = now_ms - observation['observed_at_ms']
        if age < 0:
            state, reason = 'stale', 'Observation time is in the future.'
        elif now_ms >= min(observation['expires_at_ms'], expected_row['expires_at_ms']):
            state, reason = 'stale', 'Observation is expired.'
        elif age > min(observation['max_age_ms'], expected_row['max_age_ms']):
            state, reason = 'stale', 'Observation exceeds the applicable maximum age.'
        elif mismatches:
            state, reason = 'mismatch', 'Observed binding differs from the independent expectation.'
        else:
            state, reason = 'matched', 'Fields and freshness bounds match the supplied expectation.'
        results.append({'consumer': consumer, 'state': state, 'mismatches': mismatches,
                        'reason': reason})

    return {
        'format': 'org.ozma.sdk-consumer-comparison/1',
        'results': results,
        'matched_consumers': [row['consumer'] for row in results if row['state'] == 'matched'],
        'all_matched': all(row['state'] == 'matched' for row in results),
        'authority': 'none; offline structural comparison only',
    }


def compare_json(text: str, expected: list[dict[str, Any]], *, now_ms: int) -> dict[str, Any]:
    return compare(parse_observations(text), expected, now_ms=now_ms)
