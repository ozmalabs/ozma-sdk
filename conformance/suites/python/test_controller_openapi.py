# SPDX-License-Identifier: MIT
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import call, patch
from urllib.error import HTTPError


SCRIPT = Path(__file__).resolve().parents[3] / 'scripts/project-controller-openapi.py'
spec = importlib.util.spec_from_file_location('project_controller', SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def error(code):
    return HTTPError(tool.SOURCE_URL, code, 'backend', {}, io.BytesIO())


class ControllerDownload(unittest.TestCase):
    def check(self, *responses):
        self.open = self.enterContext(patch.object(tool, 'urlopen', side_effect=responses))
        self.enterContext(patch('sys.argv', [str(SCRIPT), '--check']))
        self.enterContext(patch('sys.stderr', new_callable=io.StringIO))
        self.sleep = self.enterContext(patch('time.sleep'))
        tool.main()

    def test_transient_then_bad_pin(self):
        busy = error(503)
        with self.assertRaises(SystemExit) as failure:
            self.check(busy, io.BytesIO(b'wrong digest'))
        self.assertEqual(failure.exception.code, 2)
        self.assertTrue(busy.closed)
        self.assertEqual(self.open.call_count, 2)
        for call in self.open.call_args_list:
            self.assertEqual(call.args, (tool.SOURCE_URL,))
            self.assertTrue(0 < call.kwargs['timeout'] <= 30)

    def test_exhaustion_preserves_last_error(self):
        last = error(504)
        with self.assertRaises(HTTPError) as failure:
            self.check(error(502), error(503), last)
        self.assertIs(failure.exception, last)
        self.assertEqual(self.open.call_count, 3)
        self.assertEqual(self.sleep.call_args_list, [call(1), call(2)])

    def test_recovered_download_still_compares_exact_bytes(self):
        source = json.loads(tool.SNAPSHOT.read_bytes())
        raw = json.dumps(source).encode()
        digest = hashlib.sha256(raw).hexdigest()
        with patch.object(tool, 'SOURCE_SHA256', digest), patch.object(tool, 'SNAPSHOT') as snapshot:
            expected = (json.dumps(tool.project(source), indent=2, sort_keys=True,
                                   ensure_ascii=False) + '\n').encode()
            snapshot.read_bytes.return_value = expected
            self.check(error(503), io.BytesIO(raw))
            self.assertEqual(self.open.call_count, 2)
            snapshot.read_bytes.return_value = expected[:-1]
            with self.assertRaises(SystemExit) as failure:
                self.check(io.BytesIO(raw))
            self.assertEqual(failure.exception.code, 2)
            self.assertEqual(self.open.call_count, 1)
            snapshot.write_bytes.assert_not_called()

    def test_permanent_failure(self):
        with self.assertRaises(HTTPError) as failure:
            self.check(error(404))
        self.assertEqual(failure.exception.code, 404)
        self.assertEqual(self.open.call_count, 1)

    def test_no_backoff_beyond_deadline(self):
        with patch.object(tool, 'DOWNLOAD_TIMEOUT', 0.5, create=True), self.assertRaises(HTTPError):
            self.check(error(503))
        self.assertEqual(self.open.call_count, 1)
        self.sleep.assert_not_called()

    def test_slow_read_is_bounded(self):
        release = threading.Event()

        class Slow(io.BytesIO):
            def read(self):
                release.wait(2)
                return b''

        try:
            with patch.object(tool, 'DOWNLOAD_TIMEOUT', 0.1, create=True), self.assertRaises(TimeoutError):
                self.check(Slow())
            self.assertEqual(self.open.call_count, 1)
        finally:
            release.set()
