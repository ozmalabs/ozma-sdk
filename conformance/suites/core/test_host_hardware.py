# SPDX-License-Identifier: MIT
"""Synthetic correlation, replacement, and sensor coverage examples."""

import unittest

from test_reference import load


import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
from profile_reference import correlate, bay_occupants, hottest_group

class HostHardwareConformance(unittest.TestCase):
    def setUp(self):
        self.data = load("host-hardware-draft.json")

    def test_scoped_correlation(self):
        for case in self.data["correlation"]:
            with self.subTest(case=case["id"]):
                self.assertEqual(case["expected"], correlate(self.data["identities"], case["claims"]))
                self.assertEqual(
                    case["expected"],
                    correlate(self.data["identities"][::-1], case["claims"][::-1]),
                )

    def test_replacement_preserves_earlier_occupancy(self):
        slot = self.data["slot"]
        for view in slot["views"]:
            with self.subTest(at=view["at"]):
                self.assertEqual(view["expected"], bay_occupants(slot["history"], "bay:4", view["at"]))

    def test_aggregate_coverage_and_measured_zero(self):
        group = self.data["thermal"]
        for case in group["cases"]:
            with self.subTest(case=case["id"]):
                self.assertEqual(case["expected"], hottest_group(group, case["at"], case["missing"]))

    def test_group_uses_latest_reading_for_each_member(self):
        reading = {"subject": "sensor", "status": "observed", "unit": "Cel"}
        group = {"members": ["sensor"], "max_age": 100, "readings": [
            reading | {"value": 90, "at": 50}, reading | {"value": 95, "at": 10},
            reading | {"value": 40, "at": 20},
        ]}
        expected = {"coverage": "complete", "value": 90, "contributors": ["sensor"]}
        self.assertEqual(hottest_group(group, 50, "require-all"), expected)
        group["readings"].reverse()
        self.assertEqual(hottest_group(group, 50, "require-all"), expected)
