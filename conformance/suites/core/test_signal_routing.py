# SPDX-License-Identifier: MIT
"""Exercise admission independently of pipeline discovery and ranking."""

import json
import unittest
from pathlib import Path


import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
from profile_reference import admissible_routes

class SignalRoutingConformance(unittest.TestCase):
    def test_two_policies_rank_the_same_admissible_set(self):
        path = Path(__file__).resolve().parents[2] / "golden" / "signal-routing-draft.json"
        vector = json.loads(path.read_text(encoding="utf-8"))
        eligible, rejected = admissible_routes(vector)

        self.assertEqual(vector["expected"]["eligible"], sorted(row["id"] for row in eligible))
        self.assertEqual(vector["expected"]["rejected"], rejected)
        for metric in ("latency_ms", "disruption"):
            with self.subTest(metric=metric):
                winner = min(eligible, key=lambda row: (row[metric], row["id"]))
                self.assertEqual(vector["expected"][metric], winner["id"])
