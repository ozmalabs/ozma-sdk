# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import sys
import unittest

SUITE = Path(__file__).resolve().parents[2] / 'roundtrip'
sys.path.insert(0, str(SUITE))
from check import check, invoke


class NativeRoundTrip(unittest.TestCase):
    def test_native_profiles(self):
        check([sys.executable, str(SUITE / 'reference.py')])

    def test_unknown_native_term_cannot_be_discarded(self):
        adapter = [sys.executable, str(SUITE / 'reference.py')]
        for dialect, profile in json.loads((SUITE / 'profiles.json').read_text()).items():
            with self.subTest(dialect=dialect):
                source = (SUITE / 'fixtures' / profile['fixture']).read_bytes()
                state = json.loads(invoke(adapter, 'import', dialect, source))
                state['root']['args'].append({'op':'future:required-obligation', 'args':[]})
                invoke(adapter, 'export', dialect, json.dumps(state).encode(), reject=True)
