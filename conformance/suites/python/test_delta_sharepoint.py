# SPDX-License-Identifier: MIT
import importlib.util
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from ozma_sdk.delta_sharepoint import GraphDrive
from ozma_sdk.delta_structure import create
from ozma_sdk.ozma_delta import Structured, export_docx, propose_word


def response(version=None):
    data = BytesIO(json.dumps({'id': 'item', 'eTag': version}).encode() if version else b'content')
    data.headers = {}
    data.status = 200
    return data


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.client = GraphDrive('drive', lambda: 'fixture-token')

    @unittest.skipUnless(importlib.util.find_spec('defusedxml'), 'optional DOCX reader')
    def test_download_to_review(self):
        base = create('drive:item', ['May'], [])
        package = export_docx(
            {
                'text': 'May',
                'changes': [
                    {
                        'status': 'pending',
                        'author': 'Word',
                        'start': 0,
                        'end': 3,
                        'before': 'May',
                        'after': 'June',
                    }
                ],
            }
        )
        content = BytesIO(package)
        content.status, content.headers = 200, {}
        with patch.object(
            self.client._opener, 'open', side_effect=[response('"1"'), content, response('"1"')]
        ):
            _, data = self.client.download('item')
        with tempfile.TemporaryDirectory() as tmp:
            doc = Structured(Path(tmp) / 'proposal', base, authorize=lambda *_: True, validate=lambda _: True)
            change = propose_word(doc, 'host', base, data)
            self.assertEqual(doc.snapshot('host'), base)
            doc.review('reviewer', change, True)
            self.assertEqual(doc.snapshot('host')['blocks'][0]['text'], 'June')

    def test_redirect_and_version(self):
        redirect = HTTPError(
            'https://graph.microsoft.com/',
            302,
            'redirect',
            {'Location': 'https://test.sharepoint.com/download?opaque'},
            None,
        )
        with patch.object(
            self.client._opener, 'open', side_effect=[response('"1"'), redirect, response(), response('"1"')]
        ) as send:
            self.assertEqual(self.client.download('item'), ('"1"', b'content'))
        self.assertFalse(send.call_args_list[2].args[0].has_header('Authorization'))
        self.assertTrue(send.call_args_list[1].args[0].has_header('Authorization'))
        with (
            patch.object(
                self.client._opener, 'open', side_effect=[response('"1"'), response(), response('"2"')]
            ),
            self.assertRaises(ValueError),
        ):
            self.client.download('item')

    def test_identity_and_precondition_race(self):
        for bad in ('a/b', 'a?b', 'a#b', '..'):
            with self.assertRaises(ValueError):
                GraphDrive(bad, lambda: 'token')
            with self.assertRaises(ValueError):
                self.client.download(bad)
        stale = HTTPError('https://graph.microsoft.com/', 412, 'stale', {}, None)
        with (
            patch.object(self.client._opener, 'open', side_effect=[response('"1"'), stale]) as send,
            self.assertRaisesRegex(ValueError, 'changed'),
        ):
            self.client.upload('item', '"1"', b'new')
        self.assertEqual(send.call_count, 2)

    def test_upload(self):
        with patch.object(
            self.client._opener, 'open', side_effect=[response('"1"'), response('"2"')]
        ) as send:
            self.assertEqual(self.client.upload('item', '"1"', b'new'), '"2"')
        self.assertEqual(send.call_args.args[0].get_header('If-match'), '"1"')
        with (
            patch.object(self.client._opener, 'open', return_value=response('"2"')) as send,
            self.assertRaises(ValueError),
        ):
            self.client.upload('item', '"1"', b'new')
        self.assertEqual(send.call_count, 1)

    def test_disallow_redirect(self):
        redirect = HTTPError(
            'https://graph.microsoft.com/',
            302,
            'redirect',
            {'Location': 'https://test.sharepoint.com.invalid/file'},
            None,
        )
        with (
            patch.object(self.client._opener, 'open', side_effect=[response('"1"'), redirect]) as send,
            self.assertRaises(ValueError),
        ):
            self.client.download('item')
        self.assertEqual(send.call_count, 2)
