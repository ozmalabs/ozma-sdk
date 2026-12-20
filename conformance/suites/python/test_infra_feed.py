# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.infra_feed import feed
from ozma_sdk.infrastructure import Infrastructure


class InfraFeedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Infrastructure(Path(self.tmp.name) / 'journal', 'cluster:test')
        self.actual = {'a': None}
        plan = self.log.plan('git:example', b'plan', {'a': 'ready'}, self.actual.copy)
        self.log.apply(
            plan,
            b'plan',
            actor='operator',
            execute=lambda _: self.actual.update(a='ready') or 0,
            observe=self.actual.copy,
        )
        self.log.inspect(self.actual.copy)

    def test_order_ignores_changes_dict_order_and_cursor_is_exclusive(self):
        history = self.log.history()
        history['changes'] = dict(reversed(list(history['changes'].items())))
        records = feed(history)
        events = history['native']['events']
        self.assertEqual([record['event'] for record in records], events)
        self.assertEqual(len(feed(history, after=records[0]['point'], limit=1)), 1)
        with self.assertRaises(ValueError):
            feed(history, after='missing')

    def test_records_are_detached(self):
        history = self.log.history()
        records = feed(history)
        records[0]['event']['source'] = 'changed'
        self.assertNotEqual(history['native']['events'][0]['source'], 'changed')
