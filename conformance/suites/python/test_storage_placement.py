# SPDX-License-Identifier: MIT
import json
import unittest
from pathlib import Path

from ozma_sdk.ozma_delta import change_ir, change_ir_storage as storage


class Copies(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[2] / 'golden/storage-copies-draft-1.json'
        self.doc = json.loads(path.read_bytes())
        self.native = self.doc['native']
        self.request, self.copy, self.switch, self.fail = self.native['events']
        self.remove = {**self.fail, 'step': 'source-removed', 'evidence': 'receipt:removed'}

    def replay(self, *events):
        doc = storage.capture_copies(scope=self.doc['scope'], **{**self.native, 'events': events})
        return storage.current(doc)

    def test_outcome_does_not_undo_completed_steps(self):
        state = storage.current(self.doc)
        self.assertEqual(state['outcomes'], {'archive': 'failed'})
        self.assertEqual(state['selected'], 'vault')
        self.assertEqual(set(state['copies']), {'local', 'mirror', 'vault'})
        retire = {**self.request, 'id': 'e', 'request': 'retry', 'goal': 'retire'}
        result = self.replay(*self.native['events'], retire, {**self.remove, 'id': 'f', 'request': 'retry'})
        self.assertEqual(set(result['copies']), {'mirror', 'vault'})
        self.assertEqual(result['outcomes']['retry'], 'fulfilled')

    def test_switch_existing_copy(self):
        request = {
            **self.request,
            'goal': 'select',
            'target': 'mirror',
            'placement': self.native['copies']['mirror'],
        }
        result = self.replay(request, self.switch)
        self.assertEqual(result['selected'], 'mirror')
        self.assertEqual(result['copies'], self.native['copies'])
        self.assertEqual(result['outcomes']['archive'], 'fulfilled')

    def test_copy_and_relocate(self):
        result = self.replay({**self.request, 'goal': 'replicate'}, self.copy)
        self.assertEqual(result['selected'], 'local')
        self.assertIsNone(result['pending'])
        self.assertEqual(len(result['copies']), 3)
        steps = [self.request, self.copy, self.switch]
        self.assertEqual(self.replay(*steps)['pending'], self.request)
        result = self.replay(*steps, self.remove)
        self.assertEqual(result['revision'], 'r8')
        self.assertEqual(set(result['copies']), {'mirror', 'vault'})
        self.assertEqual(result['outcomes']['archive'], 'fulfilled')
        for invalid in (
            [self.switch],
            [self.copy, self.remove],
            [self.copy, self.copy],
            [{**self.copy, 'request': 'wrong'}],
        ):
            with self.assertRaises(ValueError):
                self.replay(self.request, *invalid)


class Placement(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[2] / 'golden/storage-placement-draft-1.json'
        self.doc = json.loads(path.read_bytes())
        self.native = self.doc['native']
        self.events = self.native['events']

    def capture(self, events):
        return storage.capture(
            scope=self.doc['scope'],
            revision=self.native['revision'],
            initial=self.native['initial'],
            events=events,
        )

    def test_archive_and_recall(self):
        self.assertEqual(self.capture(self.events), self.doc)
        self.assertEqual(storage.current(self.capture(self.events[:1]))['placement']['tier'], 'hot')
        current = storage.current(self.doc)
        self.assertEqual(current['placement']['access'], 'recall-required')
        self.assertEqual(current['pending']['request'], 'restore-1')
        for status, tier in [('failed', 'cold'), ('confirmed', 'hot')]:
            outcome = {**self.events[-1], 'status': status, 'id': 'd', 'evidence': 'receipt:restore'}
            result = storage.current(self.capture([*self.events, outcome]))
            self.assertEqual(result['revision'], 'r8')
            self.assertEqual(result['placement']['tier'], tier)
            self.assertIsNone(result['pending'])

    def test_mismatched_outcomes_and_false_results(self):
        a, b, c = self.events
        for events in ([b], [a, c], [a, b, b], [a, {**b, 'target': c['target']}]):
            with self.assertRaises(ValueError):
                self.capture(events)
        self.doc['changes']['c']['result'] = 'placement:3'
        with self.assertRaises(ValueError):
            change_ir.validate(self.doc)
