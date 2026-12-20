# SPDX-License-Identifier: MIT
"""Exact-revision schema migration coverage for downstream-only contracts."""

import json
import subprocess
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator


SDK = Path(__file__).resolve().parents[3]
FIXTURE = json.loads((SDK / "conformance/roundtrip/schema-migrations.json").read_text(encoding="utf-8"))


def schema_at(revision, path):
    raw = subprocess.run(
        ["git", "show", f"{revision}:{path}"],
        cwd=SDK,
        check=False,
        capture_output=True,
    )
    if raw.returncode:
        return None
    return json.loads(raw.stdout)


class SchemaMigrations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for revision in (*FIXTURE['historical_revisions'], FIXTURE['downstream_pin'],
                         FIXTURE['current_revision']):
            if subprocess.run(['git', 'cat-file', '-e', f'{revision}^{{tree}}'],
                              cwd=SDK, capture_output=True).returncode:
                raise RuntimeError(f'Missing SDK history for {revision}; use a full checkout')

    def test_directory_ir_is_bidirectionally_readable_at_both_historical_revisions(self):
        row = FIXTURE["schemas"]["directory-ir/1"]
        current = json.loads((SDK / row["path"]).read_text(encoding="utf-8"))
        value = row["fixture"]
        self.assertFalse(list(Draft202012Validator(current).iter_errors(value)))
        for revision in FIXTURE["historical_revisions"]:
            old_reader = schema_at(revision, row["path"])
            self.assertIsNotNone(old_reader, revision)
            # Validate the same schema-shaped payload both as historical output
            # read by the current schema and current output read historically.
            self.assertFalse(list(Draft202012Validator(current).iter_errors(value)))
            self.assertFalse(list(Draft202012Validator(old_reader).iter_errors(value)))

    def test_fixture_values_validate_on_every_existing_reader(self):
        for name, row in FIXTURE["schemas"].items():
            with self.subTest(schema=name):
                for revision in (FIXTURE["downstream_pin"], FIXTURE["current_revision"]):
                    schema = schema_at(revision, row["path"])
                    if schema is not None:
                        errors = list(Draft202012Validator(schema).iter_errors(row["fixture"]))
                        self.assertEqual(errors, [], f"{name} rejected by {revision}: {errors}")

    def test_directory_residual_accepted_by_old_and_current_rejected_by_downstream_pin(self):
        row = FIXTURE["schemas"]["directory-ir/1"]
        boundary = row["compatibility_boundary"]
        unsupported = json.loads(json.dumps(row["fixture"]))
        parent = unsupported
        for part in boundary["path"][:-2]:
            parent = parent[part]
        parent.append({"document": "directory.graph", "index": 0, "reason": boundary["value"]})
        for revision in (*FIXTURE["historical_revisions"], FIXTURE["current_revision"]):
            schema = schema_at(revision, row["path"])
            self.assertIsNotNone(schema, revision)
            self.assertFalse(list(Draft202012Validator(schema).iter_errors(unsupported)), revision)
        pin = schema_at(FIXTURE["downstream_pin"], row["path"])
        self.assertTrue(list(Draft202012Validator(pin).iter_errors(unsupported)))

    def test_four_schema_availability_is_an_executable_migration_boundary(self):
        pin = FIXTURE["downstream_pin"]
        current_revision = FIXTURE["current_revision"]
        expected_presence = {
            "directory-ir/1": (True, True),
            "zigbee-ir/1": (True, False),
            "detection-profile/1": (True, False),
            "interaction-draft/1": (False, True),
        }
        for name, row in FIXTURE["schemas"].items():
            with self.subTest(schema=name):
                pin_schema = schema_at(pin, row["path"])
                current_schema = schema_at(current_revision, row["path"])
                self.assertEqual((pin_schema is not None, current_schema is not None), expected_presence[name])
                for revision in FIXTURE["historical_revisions"]:
                    historical_schema = schema_at(revision, row["path"])
                    if name == "directory-ir/1":
                        self.assertIsNotNone(historical_schema, revision)
                        self.assertFalse(list(Draft202012Validator(historical_schema).iter_errors(row["fixture"])))
                    else:
                        # These are not “passing” migrations: the old schema
                        # reader did not exist at these revisions.
                        self.assertIsNone(historical_schema, revision)
                if name == "interaction-draft/1":
                    self.assertIsNone(pin_schema)
                    self.assertIsNotNone(current_schema)
                elif name in ("zigbee-ir/1", "detection-profile/1"):
                    self.assertIsNotNone(pin_schema)
                    self.assertIsNone(current_schema)


if __name__ == "__main__":
    unittest.main()
