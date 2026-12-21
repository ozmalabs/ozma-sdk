# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ozma_sdk.delta_agents import Agents, git


class WorkerRecovery(unittest.TestCase):
    def test_partial_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, 'init', '-q')
            git(
                root,
                '-c',
                'user.name=test',
                '-c',
                'user.email=test@example.org',
                'commit',
                '-q',
                '--allow-empty',
                '-m',
                'fixture',
            )
            base = git(root, 'rev-parse', 'HEAD')
            state = root / 'state'
            worker = Agents(root, state)
            with patch.object(worker, '_start', side_effect=OSError('offline')), self.assertRaises(OSError):
                worker.launch('one', base, 'inspect')
            worker = Agents(root, state)
            with patch.object(worker, '_start') as start:
                worker.launch('one', base, 'inspect')
                start.assert_not_called()
                worker.recover_unstarted('one')
                start.assert_called_once()
                with self.assertRaises(ValueError):
                    worker.launch('one', base, 'changed')
                (worker.directory('one') / 'output').write_text('started')
                with self.assertRaises(ValueError):
                    worker.recover_unstarted('one')
                worker.launch('two', base, 'inspect')
                worker.launch('three', base, 'inspect')
                with self.assertRaises(RuntimeError):
                    worker.launch('four', base, 'inspect')
                (worker.directory('one') / 'receipt.json').symlink_to(root / 'other')
                with self.assertRaises(ValueError):
                    worker.status('one')
