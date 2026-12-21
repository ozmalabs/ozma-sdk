# SPDX-License-Identifier: MIT
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ozma_sdk.delta_tools import Ansible, OpenTofu


class DeltaToolsTests(unittest.TestCase):
    def test_opentofu_writes_exact_plan_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as directory:

            def run(args, **kwargs):
                path = Path(args[-1])
                self.assertEqual(path.read_bytes(), b'approved plan\x00')
                self.assertEqual(args[:3], ['tofu', 'apply', '-input=false'])
                self.assertEqual(kwargs['cwd'], Path(directory))
                self.assertIs(kwargs['stdin'], subprocess.DEVNULL)
                self.assertIs(kwargs['stdout'], subprocess.DEVNULL)
                self.assertIs(kwargs['stderr'], subprocess.DEVNULL)
                self.assertEqual(kwargs['timeout'], 12)
                self.assertFalse(kwargs['check'])
                return subprocess.CompletedProcess(args, 7)

            with patch('ozma_sdk.delta_tools.subprocess.run', side_effect=run):
                self.assertEqual(OpenTofu(directory, binary='tofu', timeout=12)(b'approved plan\x00'), 7)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_ansible_is_explicitly_local_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as directory:

            def run(args, **kwargs):
                self.assertEqual(args[0], 'ansible-playbook')
                self.assertEqual(Path(args[1]).read_bytes(), b'- hosts: localhost\n')
                self.assertEqual(args[2:], ['-i', 'localhost,', '-c', 'local', '--limit', 'localhost'])
                self.assertEqual(kwargs['cwd'], Path(directory))
                self.assertEqual(kwargs['timeout'], 60)
                self.assertFalse(kwargs['check'])
                return subprocess.CompletedProcess(args, 0)

            with patch('ozma_sdk.delta_tools.subprocess.run', side_effect=run):
                self.assertEqual(Ansible(directory)(b'- hosts: localhost\n'), 0)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_timeout_propagates_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch(
                    'ozma_sdk.delta_tools.subprocess.run', side_effect=subprocess.TimeoutExpired('tofu', 1)
                ),
                self.assertRaises(subprocess.TimeoutExpired),
            ):
                OpenTofu(directory, timeout=1)(b'plan')
            self.assertEqual(list(Path(directory).iterdir()), [])
