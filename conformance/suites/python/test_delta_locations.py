# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.delta_locations import Locations


class DeltaLocations(unittest.TestCase):
    def test_rename_reuse_race_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ledger.sqlite'
            ledger = Ledger(path)
            locations = Locations(ledger, 'files')
            first = locations.bind('a')
            self.assertEqual(locations.bind('a', expected=first), first)
            self.assertEqual(locations.move('a', 'b', first), first)
            self.assertIsNone(locations.lookup('a'))
            self.assertEqual(locations.lookup('b'), first)
            locations.retire('b', first)
            second = locations.bind('b')
            self.assertNotEqual(first, second)
            self.assertEqual(locations.history('b'), [second, first])
            with self.assertRaises(ValueError):
                locations.move('b', 'a', second)
            other = Locations(Ledger(path), 'files')
            self.assertEqual(other.lookup('b'), second)
            with self.assertRaises(ValueError):
                other.bind('b', expected=first)
            self.assertEqual(other.history('b'), [second, first])
