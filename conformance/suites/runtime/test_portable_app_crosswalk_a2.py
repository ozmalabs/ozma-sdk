# SPDX-License-Identifier: MIT
"""Portable app manifest crosswalk; host behavior is deliberately not simulated."""

import hashlib
import json
import subprocess
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator


SDK = Path(__file__).resolve().parents[3]
FIXTURE = json.loads((SDK / "conformance/golden/portable-app-crosswalk-a2.json").read_text(encoding="utf-8"))
MANIFEST = json.loads((SDK / FIXTURE["sources"]["manifest"]).read_text(encoding="utf-8"))
OZMAOS_ROOT = SDK.parent / "ozmaos"
OZMAOS_MANIFEST_PATH = OZMAOS_ROOT / "apps/core-dashboard-cli/app-manifest.json"
OZMAOS_SOURCE = FIXTURE["sources"]["ozmaos_dashboard_manifest"]
if OZMAOS_ROOT.is_dir() and OZMAOS_SOURCE:
    OZMAOS_BYTES = subprocess.check_output([
        "git", "-C", str(OZMAOS_ROOT), "show",
        f"{OZMAOS_SOURCE['repository_commit']}:{OZMAOS_SOURCE['manifest_path']}",
    ])
    OZMAOS_MANIFEST = json.loads(OZMAOS_BYTES)
else:
    OZMAOS_BYTES = None
    OZMAOS_MANIFEST = None
SCHEMA = json.loads((SDK / FIXTURE["sources"]["schema"]).read_text(encoding="utf-8"))
VECTORS = json.loads((SDK / FIXTURE["sources"]["existing_envelopes"]).read_text(encoding="utf-8"))
MANIFEST_VALIDATOR = Draft202012Validator({"$defs": SCHEMA["$defs"], "$ref": "#/$defs/manifest"})


class PortableAppCrosswalkA2(unittest.TestCase):
    def test_manifest_crosswalk_matches_declared_settings_and_logging_contract(self):
        self.assertFalse(list(MANIFEST_VALIDATOR.iter_errors(MANIFEST)))
        expected = FIXTURE["manifest_expectations"]
        self.assertEqual(MANIFEST["app_id"], expected["app_id"])
        self.assertEqual(MANIFEST["package_digest"], expected["package_digest"])
        self.assertEqual(MANIFEST["sdk_contract"], expected["sdk_contract"])
        self.assertEqual(MANIFEST["settings"]["namespace"], expected["settings_namespace"])
        imports = {item["id"]: item["requirement"] for item in MANIFEST["capabilities"]}
        self.assertEqual({k for k, v in imports.items() if v == "required"}, set(expected["required_capabilities"]))
        self.assertEqual({k for k, v in imports.items() if v == "optional"}, set(expected["optional_capabilities"]))
        self.assertIn("max_record_bytes", MANIFEST["logging"])
        self.assertIn("max_records_per_minute", MANIFEST["logging"])

    def test_ozmaos_pinned_manifest_validates_and_exposes_translation_delta(self):
        consumer = FIXTURE["sources"]["ozmaos_dashboard_manifest"]
        if OZMAOS_MANIFEST is None:
            self.skipTest("adjacent OzmaOS checkout is not available; external evidence is recorded in fixture")
        self.assertEqual(consumer["manifest_path"], "apps/core-dashboard-cli/app-manifest.json")
        self.assertEqual(hashlib.sha256(OZMAOS_BYTES).hexdigest(), consumer["manifest_sha256"])
        git_blob = hashlib.sha1(b"blob " + str(len(OZMAOS_BYTES)).encode("ascii") + b"\0" + OZMAOS_BYTES).hexdigest()
        self.assertEqual(git_blob, consumer["manifest_git_blob"])
        self.assertFalse(list(MANIFEST_VALIDATOR.iter_errors(OZMAOS_MANIFEST)))
        self.assertEqual(OZMAOS_MANIFEST["schema"], MANIFEST["schema"])
        self.assertEqual(OZMAOS_MANIFEST["sdk_contract"], MANIFEST["sdk_contract"])
        self.assertNotEqual(OZMAOS_MANIFEST["app_id"], MANIFEST["app_id"])
        sdk_imports = {row["id"]: row["requirement"] for row in MANIFEST["capabilities"]}
        os_imports = {row["id"]: row["requirement"] for row in OZMAOS_MANIFEST["capabilities"]}
        self.assertEqual(os_imports["org.ozma.fs.read"], "required")
        self.assertEqual(os_imports["org.ozma.app.settings.private"], "required")
        self.assertEqual(os_imports["org.ozma.app.logging.write"], "optional")
        self.assertNotIn("org.ozma.fs.read", sdk_imports)
        self.assertNotEqual(OZMAOS_MANIFEST["package_digest"], MANIFEST["package_digest"])
        self.assertNotEqual(OZMAOS_MANIFEST["settings"]["namespace"], MANIFEST["settings"]["namespace"])

    def test_migration_reader_results_cover_only_manifest_shape(self):
        rows = FIXTURE["migration_readers"]
        self.assertEqual([row["revision"] for row in rows], [
            "86be6a6230b714756cad06b2cd337ea3f339c535",
            "5a99252da31e8d0be9aaa2a19b164635be9a4349",
            "38c45305efd67c95d306c7e090319b7a1058947f",
        ])
        self.assertEqual([row["cases"] for row in rows], [3, 3, 2])
        self.assertTrue(all(row["result"] == "pass" for row in rows))
        self.assertIn("manifest", rows[0]["direction"])
        self.assertTrue(all("validator" in row["direction"] for row in rows))

    def test_import_negotiation_rules_are_profile_rules_not_host_evidence(self):
        imports = {item["id"]: item["requirement"] for item in MANIFEST["capabilities"]}
        # The contract requires activation refusal before side effects for a denied
        # required import; optional absence must be surfaced, never treated as granted.
        self.assertEqual(imports["org.ozma.app.settings.private"], "required")
        self.assertEqual(imports["org.ozma.app.logging.write"], "optional")
        self.assertIn("required-settings-import-denied", {c["name"] for c in FIXTURE["behavioral_cases"]})
        self.assertIn("optional-logging-import-unavailable", {c["name"] for c in FIXTURE["behavioral_cases"]})
        # Existing well-formed settings request without a grant remains schema-valid:
        # authorization is explicitly outside schema validation.
        request = next(v["document"] for v in VECTORS if v["name"] == "well-formed request without grant reaches authorization denial")
        self.assertFalse(list(Draft202012Validator(SCHEMA).iter_errors(request)))

    def test_filesystem_read_is_not_a_runtime_operation(self):
        fs_request = {
            "schema": "org.ozma.portable-app/1", "request_id": "fs-read-1",
            "operation": "org.ozma.fs.read",
            "context": {"app_id": MANIFEST["app_id"], "package_digest": MANIFEST["package_digest"],
                        "instance_id": "instance-1", "session_id": "session-1", "contract_version": "1",
                        "granted_capabilities": ["org.ozma.fs.read"]},
        }
        self.assertTrue(list(Draft202012Validator(SCHEMA).iter_errors(fs_request)))
        fs_case = next(c for c in FIXTURE["behavioral_cases"] if c["name"] == "filesystem-read-is-not-a-portable-runtime-operation")
        self.assertEqual(fs_case["expectation"], "refuse_as_unregistered_and_unqualified")

    def test_schema_rejects_target_metadata_but_cannot_authenticate_package_digest(self):
        target_substitution = dict(MANIFEST, target="ozmaos")
        self.assertTrue(list(MANIFEST_VALIDATOR.iter_errors(target_substitution)))
        # A different syntactically valid digest still satisfies the manifest schema.
        # Binding that digest to installed bytes is a host/package-verifier property.
        digest_substitution = dict(MANIFEST, package_digest="sha256:" + "b" * 64)
        self.assertFalse(list(MANIFEST_VALIDATOR.iter_errors(digest_substitution)))
        self.assertIn("package-digest-substitution", {c["name"] for c in FIXTURE["behavioral_cases"]})

    def test_host_lifecycle_qualification_is_explicitly_absent(self):
        unqualified = set(FIXTURE["unqualified_host_behaviors"])
        self.assertEqual(unqualified, {
            "crash/reopen durability", "cross-instance receipt denial",
            "receipt retention and outcome_uncertain after retention loss",
            "desired/observed generations", "rollback rehearsal and effect",
        })
        # Consumer fixtures cover manifest translation, generated package identity,
        # permission negotiation and fake-provider calls, not live host durability.
        self.assertIn("settings-and-logs-are-declared", {c["name"] for c in FIXTURE["behavioral_cases"]})


if __name__ == "__main__":
    unittest.main()
