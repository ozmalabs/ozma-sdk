# SPDX-License-Identifier: MIT
"""Exercise the handoff boundary of the shared-library reference example."""
import json
from pathlib import Path
import unittest


import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
from profile_reference import can_switch

class SharedPlayback(unittest.TestCase):
    def test_upgrade_after_seek_and_wake(self):
        path = Path(__file__).resolve().parents[2] / 'golden/shared-media-library.json'
        example = json.loads(path.read_text())
        pref = example['playbackPreference']
        offers = {offer['representation']: offer for offer in example['offers']}
        self.assertEqual(offers[pref['startWith']]['state'], 'ready')
        archive = offers[pref['upgradeWhenReady']]
        handoff = dict(authorized=True, seek_generation=2, prepared_generation=2,
                       pause_ms=pref['maxInterruptionMs'])
        self.assertFalse(can_switch(pref, archive, **handoff))
        ready = dict(archive, state='ready')
        self.assertTrue(can_switch(pref, ready, **handoff))
        for change in [dict(prepared_generation=1), dict(authorized=False),
                       dict(pause_ms=pref['maxInterruptionMs'] + 1)]:
            self.assertFalse(can_switch(pref, ready, **(handoff | change)))
        self.assertFalse(can_switch(pref, dict(ready, edition='other-cut'), **handoff))
