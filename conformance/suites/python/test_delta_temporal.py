# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.delta_temporal import Timeline
from ozma_sdk.ozma_delta import Changes, Ledger


class TemporalTests(unittest.TestCase):
    def test_bitemporal_half_open_and_monotone_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / 'db')
            changes = Changes(ledger, 'scope', authorize=lambda *_: True, admit=lambda *_: True)
            changes.create('host', 'policy', 'policy', {'reviewers': ['reviewer'], 'quorum': 1})
            changes.create(
                'host', 'item', 'request', {'outcome': '1', 'contract': 'measure'}, policy='policy'
            )
            times = iter([10, 10, 10])
            timeline = Timeline(changes, clock=lambda: next(times))
            first = timeline.record(
                'host', 'item', 'established', valid_from=100, valid_until=200, reason='known'
            )
            resource = changes.read('host', 'item')['point']
            second = timeline.record(
                'host', 'item', 'expired', valid_from=200, reason='ended', parents=(resource,)
            )
            repeated = timeline.record(
                'host', 'item', 'expired', valid_from=200, reason='ended', parents=(resource,)
            )
            self.assertNotEqual(second, repeated)
            result = timeline.as_of('host', 'item', valid_at=100, known_at=10, revision=resource)
            self.assertEqual(result['point'], first)
            self.assertEqual(result['actor'], 'host')
            self.assertEqual(result['resource'], resource)
            self.assertIsNone(timeline.as_of('host', 'item', valid_at=200, known_at=10))
            self.assertEqual(timeline.as_of('host', 'item', valid_at=200, known_at=11)['point'], second)
            self.assertEqual(timeline.as_of('host', 'item', valid_at=200, known_at=11)['recorded'], 11)
            self.assertEqual(timeline.as_of('host', 'item', valid_at=200, known_at=12)['recorded'], 12)
            self.assertIsNone(timeline.as_of('host', 'item', valid_at=99, known_at=11))


if __name__ == '__main__':
    unittest.main()
