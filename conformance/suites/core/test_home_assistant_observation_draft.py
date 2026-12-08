# SPDX-License-Identifier: MIT
"""Synthetic stream projection and consumer; does not import Home Assistant or Ozma."""

import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, FormatChecker


ROOT = Path(__file__).resolve().parents[3]
SCHEMA = ROOT / 'spec/contracts/home-assistant-observation-draft-1.schema.json'


def project_state(source):
    fields = ('entity_id', 'registry_id', 'state', 'last_changed', 'last_updated')
    return {name: source[name] for name in fields if name in source}


def project(source, generation, scope):
    """Normalize the observer's record names, plus optional trusted fixture identity."""
    instance = source['instance']
    if instance not in scope:
        return None
    kind = source['kind']
    record = {'kind': kind, 'instance': instance, 'generation': generation}
    if kind == 'snapshot':
        states = [project_state(row) for row in source['states'] if row['entity_id'] in scope[instance]]
        record.update(version=source['version'], states=states)
    elif kind == 'state_changed':
        entity = source['entity_id']
        if entity not in scope[instance]:
            return None
        state = source['state']
        if state is not None and state['entity_id'] != entity:
            raise ValueError('entity ID does not match change')
        record.update(entity_id=entity, state=project_state(state) if state is not None else None)
    elif kind != 'disconnected':
        raise ValueError(f'unknown observation kind: {kind}')
    return record


def renames(previous, current):
    before = {row['registry_id']: entity for entity, row in previous.items() if 'registry_id' in row}
    return [
        {'registry_id': identity, 'from': before[identity], 'to': entity}
        for entity, row in current.items()
        if (identity := row.get('registry_id')) in before and before[identity] != entity
    ]


class Consumer:
    def __init__(self, scope):
        self.scope = scope
        self.streams = {}

    def apply(self, record):
        instance = record['instance']
        generation = record['generation']
        previous = self.streams.get(instance, {'generation': 0, 'freshness': 'stale', 'states': {}})
        kind = record['kind']
        comparison = []
        if kind == 'snapshot':
            if generation <= previous['generation']:
                return None
            states = {row['entity_id']: row for row in record['states']}
            identities = [row['registry_id'] for row in states.values() if 'registry_id' in row]
            if len(states) != len(record['states']) or len(identities) != len(set(identities)):
                raise ValueError('ambiguous snapshot identity')
            comparison = renames(previous['states'], states)
            stream = {'generation': generation, 'freshness': 'fresh', 'states': states}
        elif generation != previous['generation'] or previous['freshness'] == 'stale':
            return None
        elif kind == 'disconnected':
            stream = previous | {'freshness': 'stale'}
        else:
            entity = record['entity_id']
            state = record['state']
            states = previous['states'].copy()
            if state is None:
                states.pop(entity, None)
            else:
                if state['entity_id'] != entity:
                    raise ValueError('entity ID does not match change')
                states[entity] = state
            stream = previous | {'states': states}
        self.streams[instance] = stream
        statuses = {}
        for entity in self.scope[instance]:
            if stream['freshness'] == 'stale':
                statuses[entity] = {'status': 'stale'}
            elif entity in stream['states']:
                statuses[entity] = {'status': 'observed', 'state': stream['states'][entity]['state']}
            else:
                statuses[entity] = {'status': 'missing'}
        return {'states': statuses, 'renames': comparison}


class HomeAssistantObservationDraft(unittest.TestCase):
    def test_vectors(self):
        schema = json.loads(SCHEMA.read_text())
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        vectors = json.loads((ROOT / 'conformance/golden/home-assistant-observation-draft.json').read_text())
        for case in vectors['cases']:
            with self.subTest(case=case['id']):
                consumer = Consumer(case['scope'])
                for number, step in enumerate(case['steps'], start=1):
                    with self.subTest(step=number):
                        record = project(step['source'], step['generation'], case['scope'])
                        self.assertEqual(record, step['record'])
                        if record is not None:
                            validator.validate(record)
                        summary = consumer.apply(record) if record is not None else None
                        self.assertEqual(summary, step['summary'])
        for record in vectors['reject']:
            with self.subTest(invalid=record):
                self.assertFalse(validator.is_valid(record))
        for item in vectors['reject_projection']:
            with self.subTest(invalid=item['source']):
                with self.assertRaisesRegex(ValueError, item['error']):
                    project(item['source'], 1, item['scope'])
