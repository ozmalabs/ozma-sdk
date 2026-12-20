# SPDX-License-Identifier: MIT
import json
import unittest
from pathlib import Path

from ozma_sdk.ozma_delta import delta_fidelity as fidelity


class Fidelity(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[2] / 'golden/delta-fidelity-draft-1.json'
        self.schedule = json.loads(path.read_bytes())
        self.subject = self.schedule['subject']

    def test_windows_and_prerequisites(self):
        for at, level in [(604799, 'exact'), (604800, 'equivalent'), (2592000, 'summary'), (7776000, 'none')]:
            result = fidelity.declared_at(self.schedule, subject=self.subject, at=at)
            self.assertEqual(result['level'], level)
        result = fidelity.declared_at(self.schedule, subject=self.subject, at=0, available=['fixture:wal-7'])
        self.assertEqual(result['missing'], ['fixture:base-7'])

    def test_optional_and_expired(self):
        self.schedule['windows'] = self.schedule['windows'][:1]
        for schedule in (None, self.schedule):
            result = fidelity.declared_at(schedule, subject=self.subject, at=604800)
            self.assertEqual(result['level'], 'unknown')
        self.schedule['windows'][0]['level'] = 'partial'
        self.assertEqual(fidelity.declared_at(self.schedule, subject=self.subject, at=1)['level'], 'partial')

    def test_scope_and_intervals(self):
        for field in self.subject:
            with self.assertRaises(ValueError):
                fidelity.declared_at(self.schedule, subject={**self.subject, field: 'other'}, at=1)
        for invalid in (None, 604801, 0, False):
            self.schedule['windows'][0]['until'] = invalid
            with self.assertRaises(ValueError):
                fidelity.validate(self.schedule)
