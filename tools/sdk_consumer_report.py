# SPDX-License-Identifier: MIT
"""Offline JSON CLI comparing owner observation files to expected SDK bindings."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

import sdk_consumer_attestation as attestation


EXPECTATION_FORMAT = 'org.ozma.sdk-consumer-expectations/1'
REPORT_FORMAT = 'org.ozma.sdk-consumer-report/1'


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f'non-JSON numeric constant: {value}')


def _parse_expectations(raw: bytes) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    try:
        document = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object,
                              parse_constant=_reject_constant)
    except (RecursionError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise ValueError(f'invalid expectations JSON: {exc}') from exc
    if not isinstance(document, dict) or set(document) != {'format', 'bindings'}:
        raise ValueError('expectations envelope must contain exactly format and bindings')
    if document['format'] != EXPECTATION_FORMAT:
        raise ValueError(f'unsupported expectations format: expected {EXPECTATION_FORMAT}')
    if not isinstance(document['bindings'], list):
        raise ValueError('expectation bindings must be an array')
    return document, document['bindings']


def build_report(expectations_path: Path | str, observation_paths: list[Path | str], *,
                 now_ms: int) -> dict[str, Any]:
    """Read supplied files and emit comparison, provenance digests, and unknowns."""
    expectations_path = Path(expectations_path)
    try:
        expected_raw = expectations_path.read_bytes()
    except OSError as exc:
        raise ValueError(f'cannot read expectations file: {expectations_path}: {exc}') from exc
    _, expected = _parse_expectations(expected_raw)

    observations = []
    file_digests = []
    seen_consumers = set()
    for supplied_path in observation_paths:
        path = Path(supplied_path)
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise ValueError(f'cannot read observation file: {path}: {exc}') from exc
        try:
            document = attestation.parse_observations(raw.decode('utf-8'))
        except (RecursionError, UnicodeDecodeError, ValueError) as exc:
            raise ValueError(f'invalid observation file {path}: {exc}') from exc
        consumers = []
        for row in document['observations']:
            if not isinstance(row, dict) or not isinstance(row.get('consumer'), str):
                raise ValueError(f'observation file {path} contains a row without a consumer ID')
            consumer = row['consumer']
            if consumer not in attestation.CONSUMERS:
                raise ValueError(f'observation file {path} contains unknown consumer: {consumer!r}')
            if consumer in seen_consumers:
                raise ValueError(f'duplicate consumer across observation files: {consumer}')
            seen_consumers.add(consumer)
            consumers.append(consumer)
            observations.append(row)
        file_digests.append({
            'path': str(path),
            'sha256': hashlib.sha256(raw).hexdigest(),
            'consumers': consumers,
        })

    comparison = attestation.compare(
        {'format': attestation.FORMAT, 'observations': observations}, expected, now_ms=now_ms,
    )
    results = []
    for row in comparison['results']:
        results.append({
            **row,
            'state': 'unknown' if row['state'] == 'missing' else row['state'],
            'raw_digests': [file['sha256'] for file in file_digests
                            if row['consumer'] in file['consumers']],
        })
    return {
        'format': REPORT_FORMAT,
        'now_ms': now_ms,
        'results': results,
        'matched_consumers': comparison['matched_consumers'],
        'all_matched': comparison['all_matched'],
        'raw_digests': {
            'expectations': hashlib.sha256(expected_raw).hexdigest(),
            'observation_files': file_digests,
        },
        'executed': False,
        'authority': 'none; offline comparison only',
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expectations', type=Path, required=True)
    parser.add_argument('--observation', type=Path, action='append', default=[],
                        help='owner observation JSON file; may be repeated')
    parser.add_argument('--now-ms', type=int, required=True,
                        help='explicit comparison time in Unix milliseconds')
    args = parser.parse_args(argv)
    try:
        result = build_report(args.expectations, args.observation, now_ms=args.now_ms)
    except (OSError, ValueError) as exc:
        result = {'error': str(exc), 'executed': False,
                  'authority': 'none; offline comparison only'}
        status = 2
    else:
        status = 0
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return status


if __name__ == '__main__':
    raise SystemExit(main())
