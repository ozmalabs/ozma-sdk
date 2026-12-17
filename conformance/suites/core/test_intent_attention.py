# SPDX-License-Identifier: MIT
"""Offline consumers of pinned interaction policies; no controller dependency."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, ValidationError

GOLDEN = Path(__file__).resolve().parents[2] / 'golden'
SPEC = GOLDEN.parents[1] / 'spec'


class Conversation:
    def __init__(self, initial):
        self.presentation = initial['presentation']
        self.download = initial['download']
        self.question = None
        self.serial = 0

    def ask(self, target, text):
        self.serial += 1
        ref = f'$q{self.serial}'
        self.question = (ref, target)
        return 'question', text, ref

    def reply(self, text, reply_to, grant):
        if text == 'yes':
            if not self.question or self.question[0] != reply_to:
                return 'clarify', 'Which current question do you mean?', None
            target = self.question[1]
            if target is None:
                return 'clarify', 'Please name the target.', None
            self.question = None
            if grant != target:
                return 'denied', 'Cancellation not authorized.', target
            self.download = None  # This vector supplies a confirming provider.
            return 'cancelled', 'Download cancelled.', target
        self.question = None
        if text == 'stop' and self.presentation and self.download:
            return self.ask(None, 'Stop the reply or cancel the download?')
        if text == 'stop talking' and self.presentation:
            target, self.presentation = self.presentation, None
            return 'stopped', 'Speech stopped.', target
        if text == 'cancel download' and self.download:
            return self.ask(self.download, 'Cancel the download?')
        return 'unsupported', 'No matching request.', None


class Evening:
    def __init__(self, initial):
        self.state = initial.copy()
        self.starts = set()
        self.offers = {}

    def apply(self, step):
        state = self.state
        match step['event']:
            case 'amend':
                if step['base'] != state['revision'] or step['withdrawal'] != 'confirmed':
                    return ['amendment-unconfirmed']
                state['revision'] += 1
                state['continuation'] = step['continuation']
                return ['switch-withdrawn', 'cue-armed']
            case 'takeover':
                state['tv_owner'] = step['owner']
            case 'kickoff':
                if step['fixture'] != state['fixture'] or step['id'] in self.starts:
                    return []
                self.starts.add(step['id'])
                if state['continuation'] == 'notify':
                    return [f"notify:{state['personal_surface']}"]
                if state['tv_owner'] == state['occurrence']:
                    return ['tune:tv']
            case 'offer':
                conflicts = step['change'] == 'auto-select' and state['stated'] == 'choose the show myself'
                if step['attributed'] and step['permitted'] and not conflicts:
                    self.offers[step['id']] = 'queued'
                    return [f"queued:{state['personal_surface']}"]
            case 'review':
                if step['by'] == state['listener'] and self.offers.get(step['id']) == 'queued':
                    self.offers[step['id']] = 'presented'
                    return ['present-offer']
            case 'revoke':
                del self.offers[step['id']]
                return ['offer-withdrawn']
            case 'accept':
                if step['by'] == state['listener'] and self.offers.get(step['id']) == 'presented':
                    del self.offers[step['id']]
                    return [f"save-list:{state['playlist']}"]
        return []


class IntentAttention(unittest.TestCase):
    def test_fulfillment_discovery_envelopes(self):
        vectors = json.loads((GOLDEN / 'fulfillment-discovery.json').read_text())
        registry = json.loads((SPEC / 'registry.json').read_text())
        documents = {item['id']: item.get('document') for item in registry['schemas']}
        for vector in vectors.values():
            schema = json.loads((SPEC / documents[vector['schema']]).read_text())
            self.assertEqual(schema['$id'], vector['schema'])
            Draft202012Validator.check_schema(schema)
            validator = Draft202012Validator(schema)
            validator.validate(vector['valid'])
            for invalid in vector['invalid']:
                with self.subTest(schema=vector['schema'], invalid=invalid):
                    payload = deepcopy(vector['valid'])
                    parent = payload
                    for field in invalid['path'][:-1]:
                        parent = parent[field]
                    parent[invalid['path'][-1]] = invalid['value']
                    with self.assertRaises(ValidationError):
                        validator.validate(payload)

    def test_simple_conversation_projection(self):
        vector = json.loads((GOLDEN / 'conversation-projection.json').read_text())
        peer = Conversation(vector['initial'])
        for step in vector['steps']:
            with self.subTest(step=step):
                self.assertIn(step['selected'], step['reachable'])
                kind, text, ref = peer.reply(step['request'], step.get('reply_to'), step.get('grant'))
                projected = {'kind': kind, 'text': text}
                if ref is not None:
                    projected['ref'] = ref
                self.assertEqual(projected, step['simple'])
                if kind != 'cancelled':
                    self.assertEqual(peer.download, vector['initial']['download'])
        self.assertIsNone(peer.download)

    def test_evening(self):
        vector = json.loads((GOLDEN / 'intent-attention-evening.json').read_text())
        peer = Evening(vector['initial'])
        for step in vector['steps']:
            with self.subTest(step=step):
                self.assertEqual(peer.apply(step), step['expected'])
        self.assertEqual(peer.state, vector['final'])
