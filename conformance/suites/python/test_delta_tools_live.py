# SPDX-License-Identifier: MIT
import os
import runpy
import shutil
import unittest
from pathlib import Path


class LocalTools(unittest.TestCase):
    @unittest.skipUnless(
        os.getenv('OZMA_TEST_DAG') == '1' and shutil.which('tofu') and shutil.which('ansible-playbook'),
        'opt-in provider test',
    )
    def test_local_workflow(self):
        result = runpy.run_path(
            str(Path(__file__).resolve().parents[3] / 'examples/infrastructure/workflow.py')
        )['demo']()
        self.assertEqual(
            result['trace'], ['create:directory', 'create:marker', 'remove:marker', 'remove:directory']
        )
        self.assertEqual(set(result['compensation'].values()), {'compensated'})
