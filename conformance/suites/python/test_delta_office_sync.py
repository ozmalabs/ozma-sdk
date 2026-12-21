# SPDX-License-Identifier: MIT
import importlib.util
import tempfile
import unittest
from unittest.mock import Mock

from ozma_sdk.delta_office_sync import OfficeSync
from ozma_sdk.delta_structure import create
from ozma_sdk.ozma_delta import Structured, export_docx


class OfficeSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.changes = Mock()
        self.changes.drive.drive_id = 'drive'
        self.changes.events.return_value = [{'seq': 1, 'item': 'item', 'etag': 'e', 'deleted': True}]
        self.sync = OfficeSync(self.temp.name + '/office.sqlite', self.changes)

    def tearDown(self):
        self.sync.close()
        self.temp.cleanup()

    def test_deletion_advances_and_persists(self):
        self.assertEqual(self.sync.tick(lambda item: self.fail('deleted item must not resolve')), 'deleted')
        self.assertEqual(self.sync.progress('drive'), 1)
        self.assertEqual(self.sync.outcomes('drive'), [{'seq': 1, 'outcome': 'deleted', 'detail': None}])
        self.changes.events.assert_called_once_with(0)

    def test_transient_download_failure_does_not_advance(self):
        self.changes.events.return_value = [{'seq': 2, 'item': 'x', 'etag': 'e', 'deleted': False}]
        self.changes.download.side_effect = TimeoutError('retry')
        with self.assertRaises(TimeoutError):
            self.sync.tick(lambda item: (Mock(resource='doc'), 'user', {'resource_id': 'doc'}))
        self.assertEqual(self.sync.progress('drive'), 0)
        self.assertEqual(self.sync.outcomes('drive'), [])

    def test_unmapped_item_is_recorded(self):
        self.changes.events.return_value = [{'seq': 3, 'item': 'x', 'etag': 'e', 'deleted': False}]
        self.changes.download.return_value = ('x', 'e', b'docx')
        self.assertEqual(self.sync.tick(lambda item: None), 'unmapped')
        self.assertEqual(self.sync.progress('drive'), 3)

    @unittest.skipUnless(importlib.util.find_spec('defusedxml'), 'optional reader')
    def test_receipt_across_interruption(self):
        base = create('brief', ['Monday'], [])
        doc = Structured(self.temp.name + '/doc', base, authorize=lambda *_: True, validate=lambda _: True)
        data = export_docx(
            {
                'text': 'Monday',
                'changes': [
                    {
                        'status': 'pending',
                        'author': 'Word',
                        'start': 0,
                        'end': 6,
                        'before': 'Monday',
                        'after': 'Friday',
                    }
                ],
            }
        )
        self.changes.events.return_value = [{'seq': 1, 'item': 'word', 'etag': 'v1', 'deleted': False}]
        self.changes.download.return_value = ('word', 'v1', data)

        def resolve(_):
            return doc, 'host', base

        finish = self.sync._finish
        self.sync._finish = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            self.sync.tick(resolve)
        self.sync._finish = finish
        self.assertEqual(self.sync.tick(resolve), 'proposed')
        self.assertEqual(len(doc.reviews('owner')), 1)
        self.assertEqual(doc.snapshot('owner'), base)


if __name__ == '__main__':
    unittest.main()
