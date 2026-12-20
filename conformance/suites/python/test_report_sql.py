# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.report_sql import execute


class ReportSQLTests(unittest.TestCase):
    def setUp(self):
        self.tables = {
            'sales': (('region', 'amount'), (('east', 2), ('east', 3), ('west', 7))),
        }

    def test_cte_aggregate_and_window(self):
        names, rows = execute(
            self.tables,
            'WITH totals AS (SELECT region, SUM(amount) AS total FROM sales GROUP BY region) '
            'SELECT region, total, ROW_NUMBER() OVER (ORDER BY total) AS rank FROM totals ORDER BY total',
        )
        self.assertEqual(names, ('region', 'total', 'rank'))
        self.assertEqual(rows, (('east', 5, 1), ('west', 7, 2)))

    def test_parameters_and_limits(self):
        self.assertEqual(
            execute(self.tables, 'SELECT amount FROM sales WHERE region = :region', {'region': 'east'})[1],
            ((2,), (3,)),
        )
        with self.assertRaises(ValueError):
            execute(self.tables, 'SELECT amount FROM sales', max_rows=2)
        with self.assertRaises(ValueError):
            execute(
                self.tables,
                'WITH RECURSIVE x(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM x) SELECT n FROM x',
                max_steps=1,
            )

    def test_rejects_non_select_and_bad_input(self):
        for sql in (
            'DELETE FROM sales',
            'SELECT 1; SELECT 2',
            'PRAGMA table_info(sales)',
            'ATTACH DATABASE ":memory:" AS other',
            'SELECT load_extension("x")',
        ):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                execute(self.tables, sql)
        for tables in (
            {'bad-name': (('x',), ((1,),))},
            {'sales': (('x', 'X'), ())},
            {'sales': (('x',), ((1, 2),))},
        ):
            with self.subTest(tables=tables), self.assertRaises(ValueError):
                execute(tables, 'SELECT 1')


if __name__ == '__main__':
    unittest.main()
