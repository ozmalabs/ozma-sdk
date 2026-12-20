# SPDX-License-Identifier: MIT
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.infra_lock import scope_lock


class ScopeLockTests(unittest.TestCase):
    def test_same_scope_contends_and_different_scope_does_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'state.db'
            with scope_lock(db, 'apply'):
                with self.assertRaises(BlockingIOError), scope_lock(db, 'apply'):
                    self.fail('unexpected lock acquisition')
                with scope_lock(db, 'observe'):
                    pass

    def test_resolved_database_alias_contends(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / 'state.db'
            alias = root / 'alias.db'
            db.touch()
            alias.symlink_to(db)
            with scope_lock(db, 'apply'), self.assertRaises(BlockingIOError), scope_lock(alias, 'apply'):
                self.fail('unexpected alias lock acquisition')

    def test_contention_across_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'state.db'
            code = (
                f'from ozma_sdk.infra_lock import scope_lock\nwith scope_lock({str(db)!r}, {"apply"!r}): pass'
            )
            with scope_lock(db, 'apply'):
                result = subprocess.run(
                    [sys.executable, '-c', code],
                    env={'PYTHONPATH': str(Path(__file__).resolve().parents[3] / 'python')},
                    capture_output=True,
                    check=False,
                    text=True,
                )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('BlockingIOError', result.stderr)
