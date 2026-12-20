# SPDX-License-Identifier: MIT
import json
import runpy
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

EXAMPLE = Path(__file__).resolve().parents[3] / 'examples/ozmafs/settings.py'


class SettingsSessions(unittest.TestCase):
    def setUp(self):
        namespace = runpy.run_path(str(EXAMPLE))
        self.ns = namespace
        self.sessions = namespace['sessions']
        self.seed = namespace['SEED']

    def test_json_and_ini_views_preserve_hidden_data_and_coalesce(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'workspace'
            self.sessions.init(root, self.seed)
            json_work = self.sessions.checkout(root, 'json')
            ini_work = self.sessions.checkout(root, 'ini')

            public = json.loads((json_work / 'settings.json').read_text(encoding='utf-8'))
            public['display']['brightness'] = 82
            (json_work / 'settings.json').write_text(json.dumps(public), encoding='utf-8')
            ini = (ini_work / 'settings.ini').read_text(encoding='utf-8')
            (ini_work / 'settings.ini').write_text(
                ini.replace('language = en', 'language = fr'), encoding='utf-8'
            )

            candidate = self.sessions.candidate(root, ['json:json', 'ini:ini'])
            self.assertEqual(candidate['state']['display'], {'brightness': 82, 'language': 'fr'})
            proposals = self.sessions.collect(root, ['json:json', 'ini:ini'])
            self.assertNotIn('serial', json.dumps(proposals))
            self.assertNotIn(self.seed['serial'], json.dumps(proposals))
            with self.assertRaises(ValueError):
                self.sessions.candidate(
                    root, ['json:json', 'ini:ini'], publish=True, expected='stale-candidate'
                )
            result = self.sessions.candidate(
                root, ['json:json', 'ini:ini'], publish=True, expected=candidate['candidate']
            )
            self.assertEqual(result['generation'], 1)
            with closing(sqlite3.connect(root / 'authority.db')) as db:
                (state,) = db.execute('SELECT state FROM snapshots WHERE generation=1').fetchone()
                self.assertEqual(json.loads(state)['serial'], self.seed['serial'])
            files = dict(self.sessions.pinned_views(root))
            self.assertEqual(set(files), {'settings.json', 'settings.ini'})
            self.assertIn(b'language = fr', files['settings.ini'].read(0, 100))
            self.assertNotIn(b'serial', files['settings.json'].read(0, 1000))
            self.assertEqual(self.sessions.candidate(root, ['json:json'], publish=True)['generation'], 1)

    def test_conflicting_edits_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'workspace'
            self.sessions.init(root, self.seed)
            for session, value in (('one', 20), ('two', 90)):
                work = self.sessions.checkout(root, session)
                public = json.loads((work / 'settings.json').read_text(encoding='utf-8'))
                public['display']['brightness'] = value
                (work / 'settings.json').write_text(json.dumps(public), encoding='utf-8')
            with self.assertRaises(ValueError):
                self.sessions.candidate(root, ['one:json', 'two:json'])
            self.sessions.candidate(root, ['one:json'], publish=True)
            with self.assertRaisesRegex(ValueError, 'stale'):
                self.sessions.candidate(root, ['two:json'], publish=True)

    def test_settings_validation_and_pinned_callback(self):
        validate = self.ns['validate']
        invalid = {'display': {'brightness': 101, 'language': 'en'}, 'serial': 'hidden'}
        with self.assertRaises(ValueError):
            validate(invalid)
        files = list(self.ns['pin_json']('g1', {'display': {'brightness': 70, 'language': 'en'}}))
        self.assertEqual(files[0][0], 'settings.json')
        self.assertEqual(files[0][1].point, 'g1')
