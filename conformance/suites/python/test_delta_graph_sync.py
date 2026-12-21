# SPDX-License-Identifier: MIT
import json
import tempfile
import unittest
from unittest.mock import Mock

from ozma_sdk.delta_graph_sync import GraphChanges
from ozma_sdk.delta_sharepoint import GraphDrive


class GraphChangesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.drive = Mock(spec=GraphDrive)
        self.drive.drive_id = 'drive'
        self.sync = GraphChanges(
            self.temp.name + '/sync.sqlite', self.drive, subscription='sub', client_state='secret'
        )

    def tearDown(self):
        self.sync.close()
        self.temp.cleanup()

    def test_pages_are_atomic_durable_and_repeated_events_kept(self):
        first = 'https://graph.microsoft.com/v1.0/drives/drive/root/delta?$skiptoken=one'
        last = 'https://graph.microsoft.com/v1.0/drives/drive/root/delta?$deltatoken=two'
        self.drive._request.side_effect = [
            (200, {}, json.dumps({'value': [{'id': 'a', 'eTag': '1'}], '@odata.nextLink': first}).encode()),
            (
                200,
                {},
                json.dumps(
                    {
                        'value': [{'id': 'a', 'eTag': '2'}, {'id': 'a', 'deleted': {}}],
                        '@odata.deltaLink': last,
                    }
                ).encode(),
            ),
        ]
        self.assertEqual(self.sync.tick(), 1)
        self.assertEqual(self.sync.tick(), 2)
        self.assertEqual([e['etag'] for e in self.sync.events()], ['1', '2', None])
        self.assertEqual([e['deleted'] for e in self.sync.events()], [False, False, True])
        self.assertEqual(self.drive._request.call_args.args[0], first)

    def test_failure_does_not_advance_cursor_or_log_page(self):
        continuation = 'https://graph.microsoft.com/v1.0/drives/drive/root/delta?token=x'
        self.drive._request.side_effect = [
            (200, {}, json.dumps({'value': [], '@odata.nextLink': continuation}).encode()),
            RuntimeError('interrupted'),
            (
                200,
                {},
                json.dumps({'value': [{'id': 'x', 'eTag': 'e'}], '@odata.deltaLink': continuation}).encode(),
            ),
        ]
        self.sync.tick()
        with self.assertRaises(RuntimeError):
            self.sync.tick()
        self.sync.tick()
        self.assertEqual([e['item'] for e in self.sync.events()], ['x'])
        self.assertEqual(self.drive._request.call_args_list[2].args[0], continuation)
        self.drive.download.return_value = ('new', b'changed')
        with self.assertRaises(ValueError):
            self.sync.download(1)
        self.drive.download.return_value = ('e', b'expected')
        self.assertEqual(self.sync.download(1), ('x', 'e', b'expected'))

    def test_other_writer_wins(self):
        other = GraphChanges(self.temp.name + '/sync.sqlite', self.drive)
        self.addCleanup(other.close)
        page = (
            200,
            {},
            json.dumps(
                {
                    'value': [{'id': 'a', 'eTag': '1'}],
                    '@odata.deltaLink': 'https://graph.microsoft.com/v1.0/drives/drive/root/delta?token=1',
                }
            ).encode(),
        )

        def concurrent(*args):
            self.drive._request.side_effect = None
            self.drive._request.return_value = page
            other.tick()
            return page

        self.drive._request.side_effect = concurrent
        with self.assertRaisesRegex(ValueError, 'concurrently'):
            self.sync.tick()
        self.assertEqual(len(self.sync.events()), 1)

    def test_rejects_redirect_continuations_and_notifications_are_hints(self):
        for url in (
            'https://evil.test/v1.0/drives/drive/root/delta',
            'https://graph.microsoft.com/v1.0/drives/other/root/delta',
        ):
            self.drive._request.return_value = (
                200,
                {},
                json.dumps({'value': [], '@odata.nextLink': url}).encode(),
            )
            with self.assertRaises(ValueError):
                self.sync.tick()
            self.assertEqual(self.sync.events(), [])
        self.assertFalse(self.sync.notify('bad', 'secret'))
        self.assertTrue(self.sync.notify('sub', 'secret'))
        self.assertTrue(self.sync.wait(0))


if __name__ == '__main__':
    unittest.main()
