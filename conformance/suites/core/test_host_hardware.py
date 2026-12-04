# SPDX-License-Identifier: MIT
"""Synthetic correlation, replacement, and sensor coverage examples."""

import unittest

from test_reference import load


def verified_keys(claims):
    return {
        (claim["scope"], claim["value"])
        for claim in claims
        if claim["verified"] and claim["scope"] == "example:wwn"
    }


def correlate(identities, claims):
    keys = verified_keys(claims)
    matches = {
        identity["id"]
        for identity in identities
        if keys & verified_keys(identity["claims"])
    }
    if len(keys) > 1 or len(matches) > 1:
        return {"status": "conflicting", "resource": None}
    if not matches:
        return {"status": "unresolved", "resource": None}
    return {"status": "matched", "resource": next(iter(matches))}


def bay_occupants(history, bay, at):
    return sorted(
        record["resource"]
        for record in history
        if record["bay"] == bay
        and record["from"] <= at
        and (record["until"] is None or at < record["until"])
    )


def hottest_group(group, at, missing):
    # Each fixture member contributes at most one normalized Celsius reading.
    members = set(group["members"])
    readings = {
        entry["subject"]: entry["value"]
        for entry in group["readings"]
        if entry["subject"] in members
        and entry["status"] == "observed"
        and entry["unit"] == "Cel"
        and entry["value"] is not None
        and 0 <= at - entry["at"] <= group["max_age"]
    }
    coverage = "unavailable"
    if readings:
        coverage = "complete" if readings.keys() == members else "partial"
    value = None
    if readings and (coverage == "complete" or missing == "allow-subset"):
        value = max(readings.values())
    return {"coverage": coverage, "value": value, "contributors": sorted(readings)}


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
