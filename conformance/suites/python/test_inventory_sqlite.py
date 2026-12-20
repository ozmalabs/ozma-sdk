# SPDX-License-Identifier: MIT
import sqlite3
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.inventory_sqlite import export_copy, read_copy


class InventorySQLiteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'inventory.sqlite'
        self.state = {
            'devices': [{'id': 1, 'name': 'Fan', 'location_id': 1, 'limit': 60}],
            'locations': [{'id': 1, 'name': 'Room'}],
        }

    def tearDown(self):
        self.temp.cleanup()

    def test_round_trip_and_real_sqlite_edit(self):
        export_copy(self.path, self.state)
        self.assertEqual(read_copy(self.path), self.state)
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE devices SET "limit" = 75 WHERE id = 1')
        self.assertEqual(read_copy(self.path)['devices'][0]['limit'], 75)

    def test_rejects_malformed_state_and_schema_tampering(self):
        for bad in (
            {'devices': [], 'locations': [], 'extra': []},
            {'devices': [{'id': True, 'name': 'x', 'location_id': 1, 'limit': 60}], 'locations': []},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                export_copy(self.path, bad)
        export_copy(self.path, self.state)
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE extra(x)')
        with self.assertRaises(ValueError):
            read_copy(self.path)

    def test_rejects_invalid_database_values(self):
        export_copy(self.path, self.state)
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE devices SET "limit" = 101 WHERE id = 1')
        with self.assertRaises(ValueError):
            read_copy(self.path)


if __name__ == '__main__':
    unittest.main()
