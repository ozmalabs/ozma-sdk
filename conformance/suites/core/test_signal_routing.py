# SPDX-License-Identifier: MIT
"""Exercise admission independently of pipeline discovery and ranking."""

import json
import unittest
from pathlib import Path


class SignalRoutingConformance(unittest.TestCase):
    def test_two_policies_rank_the_same_admissible_set(self):
        path = Path(__file__).resolve().parents[2] / "golden" / "signal-routing-draft.json"
        vector = json.loads(path.read_text(encoding="utf-8"))
        eligible = []
        rejected = {}
        for candidate in vector["candidates"]:
            operations = set(candidate["operations"])
            if not set(vector["required_streams"]) <= set(candidate["streams"]):
                rejected[candidate["id"]] = "required-stream"
            elif not operations <= set(vector["granted_operations"]):
                rejected[candidate["id"]] = "grant"
            elif not operations <= set(vector["enforced_operations"]):
                rejected[candidate["id"]] = "aperture"
            else:
                eligible.append(candidate)

        self.assertEqual(vector["expected"]["eligible"], sorted(row["id"] for row in eligible))
        self.assertEqual(vector["expected"]["rejected"], rejected)
        for metric in ("latency_ms", "disruption"):
            with self.subTest(metric=metric):
                winner = min(eligible, key=lambda row: (row[metric], row["id"]))
                self.assertEqual(vector["expected"][metric], winner["id"])
