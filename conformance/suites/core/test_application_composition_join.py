# SPDX-License-Identifier: MIT
"""Deterministic refusal vectors for joining existing application records."""

import json
import unittest
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource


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
        next(binding for binding in hintsdoc["hints"]["bindings"] if binding["task"] == comp["task_id"] and binding.get("widget") == comp["hint"]["widget_id"])
        return "unresolved_widget" if comp["hint"]["widget_id"] not in package["widgets"] else None
    if case["scope"] == "complete-join":
        join = FIXTURE["valid_join"]
        app = join["application"]
        hint = join["hint"]
        portable = join["portable_manifest"]
        task = app["tasks"].get(join["task_id"])
        if app["app_id"] != package["id"] or app["app_id"] != portable["app_id"]:
            return "application_id_mismatch"
        service = join["service"]
        registered = next((record for record in appdoc["contracts"] if record["id"] == service["contract"] and record["revision"] == service["revision"]), None)
        registered = contract if contract["id"] == service["contract"] and contract["revision"] == service["revision"] else registered
        if task is None or (task["contract"], task["revision"], task["operation"]) != (service["contract"], service["revision"], service["operation"]) or registered is None or service["operation"] not in registered["operations"]:
            return "task_service_contract_mismatch"
        if hint["app_id"] != app["app_id"] or hint["revision"] != app["revision"] or not any(binding["surface"] == "native" and binding["task"] == join["task_id"] and binding.get("widget") == join["widget_id"] for binding in hint["bindings"]) or join["widget_id"] not in package["widgets"]:
            return "unresolved_widget"
        if portable["package_digest"] != join["live_instance"]["package_digest"] or portable["sdk_contract"] != "1":
            return "portable_context_mismatch"
        imports = {entry["id"]: entry for entry in portable["capabilities"]}
        if any(imports.get(item["id"], {}).get("requirement") != item["requirement"] or (item["requirement"] == "required" and not item["available"]) for item in join["imports"]):
            return "required_import_unavailable"
        if not set(join["grant"]["requested"]).issubset(join["grant"]["available"]) or not set(task["permissions"]).issubset(join["grant"]["requested"]):
            return "grant_widening"
        instance = join["live_instance"]
        if instance["app_id"] != app["app_id"] or not instance["instance_id"] or not instance["session_id"]:
            return "wrong_app_instance"
        handle = join["handle"]
        now = datetime.fromisoformat(handle["now"].replace("Z", "+00:00"))
        expiry = datetime.fromisoformat(handle["expires_at"].replace("Z", "+00:00"))
        if handle["ownership"] != "borrowed" or handle["owner_instance_id"] != instance["instance_id"] or handle["borrower_instance_id"] != instance["instance_id"] or now >= expiry:
            return "borrow_invalid"
        return None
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

    def test_complete_join_accepts_coherent_records(self):
        join = FIXTURE["valid_join"]
        package = load_source("authoring_package")
        schemas = {
            "application": "spec/schemas/display/application-draft-1.schema.json",
            "hint": "spec/schemas/display/presentation-hints-draft-1.schema.json",
            "portable_manifest": "spec/schemas/runtime/portable-app-v1.schema.json",
            "authoring_package": "spec/schemas/display/authoring-package-v1.schema.json",
        }
        for record_name, schema_path in schemas.items():
            schema = json.loads((SDK / schema_path).read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(schema)
            record = package if record_name == "authoring_package" else join[record_name]
            registry = Registry().with_resource(
                "https://ozma.io/schemas/display/ir-v1.schema.json",
                Resource.from_contents(json.loads((SDK / "spec/schemas/display/ir-v1.schema.json").read_text(encoding="utf-8"))),
            )
            Draft202012Validator(schema, registry=registry).validate(record)
        self.assertIsNone(verify("valid-complete-application-join"))
        self.assertEqual(join["application"]["app_id"], package["id"])
        self.assertEqual(join["portable_manifest"]["app_id"], package["id"])


if __name__ == "__main__":
    unittest.main()
