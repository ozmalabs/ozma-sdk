# SPDX-License-Identifier: MIT
"""Schema shape checks for boot-integrity evidence claims.

These tests validate envelopes only. They do not verify attestations, trusted
signers, boot state, Control decisions, or data-disposition receipts.
"""

import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator


SDK = Path(__file__).resolve().parents[3]
SCHEMA = json.loads(
    (SDK / "spec/schemas/core/boot-integrity-claim-v1.schema.json").read_text(
        encoding="utf-8"
    )
)
VECTORS = json.loads(
    (SDK / "conformance/golden/boot-integrity-claim-v1.json").read_text(
        encoding="utf-8"
    )
)


class BootIntegrityClaimConformance(unittest.TestCase):
    def test_schema_is_valid(self):
        Draft202012Validator.check_schema(SCHEMA)

    def test_golden_envelopes(self):
        validator = Draft202012Validator(SCHEMA)
        for vector in VECTORS:
            with self.subTest(vector=vector["name"]):
                errors = list(validator.iter_errors(vector["document"]))
                self.assertFalse(errors, [error.message for error in errors])

    def test_self_report_without_appraisal_is_not_trusted(self):
        vector = next(
            item["document"] for item in VECTORS
            if item["expected"] == "schema-valid-but-untrusted"
        )
        Draft202012Validator(SCHEMA).validate(vector)
        self.assertEqual(vector["mode"]["claim_status"], "self_reported")
        self.assertEqual(vector["appraisal"]["status"], "unavailable")
        self.assertIn("Self-report only", vector["appraisal"]["limitations"][0])

    def test_mutable_mode_does_not_satisfy_protected_claim_by_name(self):
        vector = next(
            item["document"] for item in VECTORS
            if item["name"] == "development transition records a Control decision and data disposition"
        )
        Draft202012Validator(SCHEMA).validate(vector)
        self.assertEqual(vector["mode"]["value"], "development")
        self.assertIn("Does not satisfy protected", vector["appraisal"]["limitations"][0])
        self.assertTrue(vector["transition"]["decision_ref"]["id"])
        self.assertTrue(vector["transition"]["data_disposition_refs"])


if __name__ == "__main__":
    unittest.main()
