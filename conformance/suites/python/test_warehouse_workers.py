# SPDX-License-Identifier: MIT
import threading
import unittest
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

from ozma_sdk.warehouse import Query, Table, Warehouse


class WarehouseWorkerTests(unittest.TestCase):
    def setUp(self):
        self.warehouse = Warehouse({'source': Table('pinned', ('n',), ((1,), (2,)))})
        self.queries = {
            'left': Query(('source',), 'select n from source'),
            'right': Query(('source',), 'select n * 2 as n from source'),
            'joined': Query(
                ('left', 'right'),
                'select left.n, right.n as doubled from left join right on left.n = right.n / 2',
            ),
        }

    def test_ready_steps_run_concurrently_and_match_sequential_result(self):
        barrier = threading.Barrier(2)

        def execute(inputs, sql, params, **kwargs):
            if sql != self.queries['joined'].sql:
                barrier.wait(timeout=5)
            from ozma_sdk.report_sql import execute as run_sql

            args = (inputs, sql, params)
            return run_sql(*args, **kwargs)

        expected = self.warehouse.run(self.queries)
        with ThreadPoolExecutor(max_workers=2) as pool:
            actual = self.warehouse.run(self.queries, executor=pool, execute=execute)
        self.assertEqual(actual.manifest['id'], expected.manifest['id'])

    def test_process_pool_result_matches_sequential(self):
        expected = self.warehouse.run(self.queries)
        with ProcessPoolExecutor(max_workers=2) as pool:
            actual = self.warehouse.run(self.queries, executor=pool)
        self.assertEqual(actual.manifest['id'], expected.manifest['id'])

    def test_failure_propagates_and_cancels_pending(self):
        started = threading.Event()

        def execute(*args, **kwargs):
            started.set()
            raise RuntimeError('worker failed')

        with ThreadPoolExecutor(max_workers=1) as pool, self.assertRaisesRegex(RuntimeError, 'worker failed'):
            self.warehouse.run(self.queries, executor=pool, execute=execute)
        self.assertTrue(started.is_set())


if __name__ == '__main__':
    unittest.main()
