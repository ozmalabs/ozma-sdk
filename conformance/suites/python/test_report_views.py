# SPDX-License-Identifier: MIT
import csv
import io
import json
import sqlite3
import unittest

from ozma_sdk.report_views import entries


class ReportViews(unittest.TestCase):
    def test_projections(self):
        rows = ((1, 'safe', b'\x00\xff', None), (2, '=SUM(A1:A2)', b'', 1.5))
        files = dict(entries({'sales': (('id', 'label', 'payload', 'optional'), rows)}, {'version': 1}))
        read = lambda name: files[name].read(0, files[name].size)
        self.assertEqual(json.loads(read('manifest.json')), {'version': 1})
        db = sqlite3.connect(':memory:')
        try:
            db.deserialize(read('reports.sqlite'))
            self.assertEqual(db.execute('SELECT * FROM sales').fetchall(), list(rows))
            self.assertEqual(
                db.execute(
                    'SELECT typeof(id), typeof(label), typeof(payload), typeof(optional) FROM sales'
                ).fetchone(),
                ('integer', 'text', 'blob', 'null'),
            )
        finally:
            db.close()
        self.assertEqual(
            list(csv.reader(io.StringIO(read('csv/sales.csv').decode()))),
            [
                ['id', 'label', 'payload', 'optional'],
                ['1', 'safe', 'base64:AP8=', ''],
                ['2', "'=SUM(A1:A2)", 'base64:', '1.5'],
            ],
        )
        self.assertEqual(
            json.loads(read('json/sales.json')),
            [
                ['id', 'label', 'payload', 'optional'],
                [1, 'safe', {'$binary': 'AP8='}, None],
                [2, '=SUM(A1:A2)', {'$binary': ''}, 1.5],
            ],
        )

    def test_rejects_unsafe_identifiers(self):
        with self.assertRaises(ValueError):
            entries({'sales; DROP TABLE sales': (('x',), ())}, {})


if __name__ == '__main__':
    unittest.main()
