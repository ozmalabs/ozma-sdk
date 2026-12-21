# SPDX-License-Identifier: MIT
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.delta_projection import Projection


class DeltaProjectionTests(unittest.TestCase):
    def test_secret_omission_chain_replay_and_policy_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Ledger(Path(directory) / 'source.db')
            destination = Ledger(Path(directory) / 'destination.db')
            a = source.append('private', 'event', {'secret': 'alpha'})
            hidden = source.append('private', 'event', {'secret': 'beta'}, parents=[a])
            source.append('private', 'event', {'secret': 'gamma'}, parents=[hidden])
            project = Projection(
                source,
                destination,
                policy='public-v1',
                scope='public',
                allow=lambda record: (
                    None if record['ref']['secret'] == 'beta' else {'label': record['ref']['secret']}
                ),
            )
            points = project.project()
            self.assertEqual(points, project.project())
            output = destination.feed()
            self.assertEqual(len(output), 2)
            self.assertEqual(output[1]['parents'], [points[a]])
            self.assertNotIn('secret', str(output))
            self.assertNotIn('beta', str(output))
            with self.assertRaises(ValueError):
                Projection(
                    source, destination, policy='public-v2', scope='public', allow=lambda record: {}
                ).project()
            with self.assertRaises(ValueError):
                Projection(
                    source, destination, policy='public-v1', scope='public', allow=lambda _: None
                ).project()
            self.assertEqual(output, destination.feed())

    def test_identical_fields_get_distinct_points(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Ledger(Path(directory) / 'source.db')
            destination = Ledger(Path(directory) / 'destination.db')
            a = source.append('s', 'kind', {'x': 1})
            b = source.append('s', 'kind', {'x': 2})
            points = Projection(
                source, destination, policy='p', scope='s', allow=lambda _: {'same': True}
            ).project()
            self.assertNotEqual(points[a], points[b])
            self.assertEqual(len(destination.feed()), 2)
            with closing(sqlite3.connect(source.path)) as db, db:
                db.execute('DELETE FROM delta_ledger WHERE point=?', (b,))
            with self.assertRaises(ValueError):
                Projection(
                    source, destination, policy='p', scope='s', allow=lambda _: {'same': True}
                ).project()


if __name__ == '__main__':
    unittest.main()
