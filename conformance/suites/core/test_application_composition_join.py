# SPDX-License-Identifier: MIT
"""Deterministic refusal vectors for joining existing application records."""

import json
import unittest
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator


SDK = Path(__file__).resolve().parents[3]
FIXTURE_PATH = SDK / "conformance/golden/application-composition-join.json"
FIXTURE = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def load_source(name):
    return json.loads((SDK / FIXTURE["sources"][name]).read_text(encoding="utf-8"))


def verify(case_name):
    appdoc = load_source("application")
    contract = load_source("service_contract")
    hintsdoc = load_source("hints")
    package = load_source("authoring_package")
    manifest = load_source("portable_manifest")
    comp = FIXTURE["composition"]
    case = next(case for case in FIXTURE["cases"] if case["name"] == case_name)
    case_data = FIXTURE.get("case_inputs", {}).get(case_name, {})
    expected_reason = case["reason"]

    if case["scope"] == "full-composition":
        return "application_id_mismatch" if len({appdoc["application"]["app_id"], package["id"], manifest["app_id"], comp["application_id"]}) != 1 else None
    if case["scope"] == "task-service":
        task = appdoc["application"]["tasks"][comp["task_id"]]
        service = comp["service"]
        return "task_service_contract_mismatch" if (task["contract"], task["revision"], task["operation"]) != (service["contract"], service["revision"], service["operation"]) else None
    if case["scope"] == "hint-widget":
        hint = next(binding for binding in hintsdoc["hints"]["bindings"] if binding["task"] == comp["task_id"] and binding.get("widget") == comp["hint"]["widget_id"])
        return "unresolved_widget" if comp["hint"]["widget_id"] not in package["widgets"] else None
    if case["scope"] == "grant":
        return "grant_widening" if not set(comp["grant"]["requested"]).issubset(comp["grant"]["available"]) else None
    if case["scope"] == "live-instance":
        instance_id = case_data.get("borrower_instance_id", comp["live_instance"]["instance_id"])
        return "wrong_app_instance" if instance_id != comp["live_instance"]["instance_id"] else None
    if case["scope"] == "handle-lifetime":
        borrowed = next(handle for handle in comp["handles"] if handle["ownership"] == "borrowed")
        now = datetime.fromisoformat(case_data.get("now", borrowed["now"]).replace("Z", "+00:00"))
        expiry = datetime.fromisoformat(borrowed["expires_at"].replace("Z", "+00:00"))
        borrower = case_data.get("borrower_instance_id", borrowed["borrower_instance_id"])
        return "expired_borrow" if now >= expiry else ("wrong_app_instance" if borrower != borrowed["owner_instance_id"] else None)
    if case["scope"] == "handle-transfer":
        transfer = case_data["transfer"]
        if not transfer["requested"] or not transfer["explicit"]:
            return "transfer_not_explicit"
        # The registered storage-open contract scopes the opaque handle to its
        # caller and broker incarnation; explicit intent cannot change that.
        return "handle_scope_prevents_transfer"
    raise AssertionError(f"unknown case scope: {case['scope']}")


class ApplicationCompositionJoin(unittest.TestCase):
    def test_fixture_references_and_schemas(self):
        self.assertEqual(FIXTURE["schema"], "org.ozma.application-composition-join/1")
        self.assertEqual(set(FIXTURE["sources"]), {
            "application", "service_contract", "hints", "authoring_package",
            "portable_manifest", "application_identity_prose", "portable_runtime_prose",
            "authoring_prose", "storage_contract_prose",
        })
        for name, path in FIXTURE["sources"].items():
            self.assertTrue((SDK / path).is_file(), name)
        service = load_source("service_contract")
        contract_schema = json.loads((SDK / "spec/schemas/core/service-contract-v1.schema.json").read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(contract_schema)
        Draft202012Validator(contract_schema).validate(service)
        self.assertIn("open", service["operations"])
        manifest = load_source("portable_manifest")
        imports = {entry["id"]: entry["requirement"] for entry in manifest["capabilities"]}
        declared_imports = {entry["id"]: entry["requirement"] for entry in FIXTURE["composition"]["imports"]}
        self.assertEqual(declared_imports, imports)
        availability = {entry["id"]: entry["available"] for entry in FIXTURE["composition"]["imports"]}
        self.assertTrue(availability["org.ozma.app.settings.private"])
        self.assertFalse(availability["org.ozma.app.logging.write"])
        self.assertEqual(FIXTURE["composition"]["portable_manifest"]["app_id"], manifest["app_id"])
        self.assertEqual(FIXTURE["composition"]["portable_manifest"]["package_digest"], manifest["package_digest"])
        self.assertTrue(all((SDK / source["path"]).is_file() for source in FIXTURE["normative_sources"]))

    def test_case_outcomes_are_derived_from_retained_records(self):
        for case in FIXTURE["cases"]:
            with self.subTest(case=case["name"]):
                result = verify(case["name"])
                if case["expected"] == "accepted":
                    self.assertIsNone(result, case)
                else:
                    self.assertEqual(result, case["reason"], case)

    def test_fixture_records_are_not_claimed_as_one_valid_join(self):
        app = load_source("application")["application"]
        package = load_source("authoring_package")
        manifest = load_source("portable_manifest")
        self.assertNotEqual(app["app_id"], package["id"])
        self.assertNotEqual(app["app_id"], manifest["app_id"])
        self.assertNotEqual(package["id"], manifest["app_id"])


if __name__ == "__main__":
    unittest.main()
