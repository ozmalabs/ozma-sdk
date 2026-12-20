# SPDX-License-Identifier: MIT
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.infrastructure import Infrastructure


class DeltaLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'ledger.sqlite'
        self.ledger = Ledger(self.path)

    def test_causal_feed_impact_and_restart_replay(self):
        root = self.ledger.append('a', 'root', {'v': 1})
        cross = self.ledger.append('b', 'child', 'x', parents=(root,))
        tail = self.ledger.append('a', 'tail', 'z', parents=(cross,))
        restarted = Ledger(self.path)
        self.assertEqual(restarted.append('a', 'root', {'v': 1}), root)
        self.assertEqual(restarted.impact(root), [cross, tail])
        rows = restarted.feed()
        rows[0]['ref']['v'] = 9
        self.assertEqual(restarted.feed()[0]['ref'], {'v': 1})
        self.assertEqual([row['point'] for row in restarted.feed(after=root)], [cross, tail])
        with self.assertRaises(ValueError):
            restarted.feed(after='unknown')
        with self.assertRaises(ValueError):
            restarted.append('b', 'missing', None, parents=('unknown',))

    def test_ingests_actual_infrastructure_journal_replay(self):
        journal = Infrastructure(Path(self.tmp.name) / 'journal.sqlite', 'cluster:test')
        actual = {'a': None}
        plan = journal.plan('git:example', b'plan', {'a': 'ready'}, actual.copy)
        journal.apply(
            plan,
            b'plan',
            actor='operator',
            execute=lambda _: actual.update(a='ready') or 0,
            observe=actual.copy,
        )
        history = journal.history()
        last = next(reversed(history['changes']))
        for invalid in ('not-a-list', ['unknown']):
            with self.assertRaises(ValueError):
                self.ledger.ingest(history, links={last: invalid})
            self.assertEqual(self.ledger.feed(), [])
        translated = self.ledger.ingest(history)
        self.assertEqual(len(translated), len(history['changes']))
        self.assertEqual(len(self.ledger.feed()), len(history['changes']))
        self.assertEqual(self.ledger.ingest(history), translated)

    def test_impact_rejects_corruption(self):
        root = self.ledger.append('a', 'root', 'first')
        self.ledger.append('b', 'child', 'next', parents=[root])
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('UPDATE delta_ledger SET seq=10 WHERE point=?', (root,))
        with self.assertRaises(ValueError):
            self.ledger.impact(root)

    def test_ingest_beyond_first_page(self):
        from ozma_sdk.infrastructure import MAPPING, _changes

        events = [
            {
                'kind': 'plan',
                'time_ns': i,
                'policy': None,
                'compensates': None,
                'source': 'test',
                'artifact': 'a' * 64,
                'before': {'api': None},
                'desired': {'api': 'ready'},
            }
            for i in range(101)
        ]
        changes = _changes('cluster', events)
        history = {
            'schema': 'org.ozma.change-ir/1',
            'scope': 'cluster',
            'mapping': MAPPING,
            'changes': dict(reversed(list(changes.items()))),
            'native': {'events': events},
        }
        translated = self.ledger.ingest(history)
        self.assertEqual(len(translated), 101)
        cursor = self.ledger.feed()[-1]['point']
        self.assertEqual(self.ledger.feed(after=cursor)[0]['point'], translated[next(reversed(changes))])

    def test_concurrent_duplicate_writes_are_idempotent(self):
        def append(_):
            return Ledger(self.path).append('shared', 'same', {'key': 'value'})

        with ThreadPoolExecutor(max_workers=8) as pool:
            points = list(pool.map(append, range(32)))
        self.assertEqual(len(set(points)), 1)
        self.assertEqual(len(self.ledger.feed()), 1)


if __name__ == '__main__':
    unittest.main()
