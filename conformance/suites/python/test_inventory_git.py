# SPDX-License-Identifier: MIT
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.inventory_git import export_copy, read_copy


class InventoryGit(unittest.TestCase):
    @unittest.skipUnless(shutil.which('git'), 'requires Git')
    def test_snapshot_and_committed_edit(self):
        state = {
            'devices': [{'id': 1, 'name': 'Fan', 'location_id': 1, 'limit': 60}],
            'locations': [{'id': 1, 'name': 'Room'}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'copy'
            base = export_copy(repo, state)
            self.assertEqual(read_copy(repo, base), state)
            data = json.loads((repo / 'devices/1.json').read_bytes())
            data['limit'] = 75
            (repo / 'devices/1.json').write_text(json.dumps(data), encoding='utf-8')
            subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
            subprocess.run(
                [
                    'git',
                    '-C',
                    str(repo),
                    '-c',
                    'user.name=Tester',
                    '-c',
                    'user.email=test@example.org',
                    'commit',
                    '-m',
                    'edit',
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            self.assertEqual(read_copy(repo, base)['devices'][0]['limit'], 75)
            (repo / 'devices/1.json').write_text('{', encoding='utf-8')
            with self.assertRaises(ValueError):
                read_copy(repo, base)

    def test_rejects_invalid_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = {
                'devices': [{'id': 1, 'name': 'Fan', 'location_id': 2, 'limit': 60}],
                'locations': [{'id': 1, 'name': 'Room'}],
            }
            with self.assertRaises(ValueError):
                export_copy(Path(tmp) / 'copy', state)
