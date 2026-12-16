# SPDX-License-Identifier: MIT
import hashlib
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[3]
FIXTURE_PATH = ROOT / "conformance/golden/interface-intent-i0.json"
FIXTURE = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
INTENT_SCHEMA_PATH = ROOT / "spec/schemas/display/interface-intent-draft-1.schema.json"
INTENT_SCHEMA = json.loads(INTENT_SCHEMA_PATH.read_text(encoding="utf-8"))


def validator(path):
    schema = json.loads((ROOT / path).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, registry=SCHEMA_REGISTRY, format_checker=FormatChecker())


def unique(values):
    return len(values) == len(set(values))


def validate_bound_input(binding_generation, current_generation, access_granted):
    if not access_granted or binding_generation != current_generation:
        raise ValueError("stale or revoked binding")


def validate_intent_references(intent):
    collections = {name: [record["id"] for record in intent[name]]
                   for name in ("content", "controls", "tasks", "groups", "rules")}
    if any(not unique(ids) for ids in collections.values()):
        raise ValueError("duplicate record ID within collection")
    all_ids = [value for ids in collections.values() for value in ids]
    known = set(all_ids)
    for group in intent["groups"]:
        if any(member not in known for member in group["members"]):
            raise ValueError("dangling group member")
    for rule in intent["rules"]:
        if any(subject not in known for subject in rule["subjects"]):
            raise ValueError("dangling rule subject")
        if rule.get("condition", {}).get("operator") not in (None, "equals", "not-equals"):
            raise ValueError("unknown condition operator")
        def check_expression(expression):
            if "name" in expression:
                if expression["name"] not in {item["id"] for item in FIXTURE_VOCAB["predicates"]}:
                    raise ValueError("unknown predicate")
                if expression["subject"] not in known:
                    raise ValueError("dangling predicate subject")
            else:
                key = "all" if "all" in expression else "any"
                for child in expression[key]:
                    check_expression(child)
        check_expression(rule["expression"])


FIXTURE_VOCAB = json.loads((ROOT / "conformance/golden/interface-predicate-v1.json").read_text(encoding="utf-8"))
LOCAL_SCHEMAS = [
    "spec/schemas/display/ir-v1.schema.json",
    "spec/schemas/display/application-draft-1.schema.json",
    "spec/schemas/display/application-identity-draft-1.schema.json",
    "spec/schemas/display/authoring-package-v1.schema.json",
    "spec/schemas/display/source-v1.schema.json",
    "spec/schemas/display/report-v1.schema.json",
    "spec/schemas/display/interface-intent-draft-1.schema.json",
    "spec/schemas/display/interface-predicate-v1.schema.json",
    "spec/schemas/display/interface-host-snapshot-v1.schema.json",
    "spec/schemas/display/interface-resolution-v1.schema.json",
]
SCHEMA_REGISTRY = Registry()
for schema_path in LOCAL_SCHEMAS:
    schema_document = json.loads((ROOT / schema_path).read_text(encoding="utf-8"))
    SCHEMA_REGISTRY = SCHEMA_REGISTRY.with_resource(schema_document["$id"], Resource.from_contents(schema_document))


class InterfaceIntentI0(unittest.TestCase):
    def test_i0_schemas_are_valid_and_shared_fixture_references_resolve_offline(self):
        paths = [
            "spec/schemas/display/interface-intent-draft-1.schema.json",
            "spec/schemas/display/interface-predicate-v1.schema.json",
            "spec/schemas/display/interface-host-snapshot-v1.schema.json",
            "spec/schemas/display/interface-resolution-v1.schema.json",
            "spec/schemas/display/application-draft-1.schema.json",
            "spec/schemas/display/application-identity-draft-1.schema.json",
            "spec/schemas/display/authoring-package-v1.schema.json",
            "spec/schemas/display/source-v1.schema.json",
            "spec/schemas/display/report-v1.schema.json",
        ]
        for path in paths:
            with self.subTest(path=path):
                validator(path)
        validator(paths[1]).validate(FIXTURE_VOCAB)
        validator("spec/schemas/display/application-identity-draft-1.schema.json").validate(FIXTURE["identity"])
        validator("spec/schemas/display/authoring-package-v1.schema.json").validate(FIXTURE["authoring"])
        for path, key in [("spec/schemas/display/interface-host-snapshot-v1.schema.json", "host_snapshot"),
                          ("spec/schemas/display/interface-resolution-v1.schema.json", "resolution")]:
            validator(path).validate(FIXTURE[key])
        validator("spec/schemas/display/report-v1.schema.json").validate({"direction": "export", "source_format": "html", "target_format": "ozma", "translator": "reference", "translator_version": "1", "fidelity": "semantic"})
        validator("spec/schemas/display/source-v1.schema.json").validate({"source_format": "html", "source_hash": "a" * 64, "lossless": True})
        validator("spec/schemas/display/translation-evidence-v1.schema.json").validate({"schema": "org.ozma.translation-evidence/1", "adapter": "html-static-form", "adapter_version": "1", "direction": "import", "mode": "standalone", "source": {"format": "html", "sha256": "a" * 64, "basis": "declared"}, "capture": {"lossless": True, "bounded": True, "executed": False}, "features": [{"feature": "submit", "verdict": "preserved", "source_basis": "declared"}], "verdict": "partial"})
        Draft202012Validator(INTENT_SCHEMA, registry=SCHEMA_REGISTRY).validate(FIXTURE["intent"])
        validate_intent_references(FIXTURE["intent"])
        for source in FIXTURE["sources"].values():
            self.assertTrue((ROOT / source).is_file(), source)

    def test_shared_pilot_trace_preserves_selection_draft_and_single_effect(self):
        trace = FIXTURE["trace"]
        self.assertEqual([step["step"] for step in trace], list(range(1, 10)))
        self.assertEqual([step["effect_count"] for step in trace], [0, 0, 0, 0, 0, 0, 1, 1, 1])
        self.assertEqual(trace[3]["state_after"], {"selected": "studio-b", "active": "studio-a", "draft": "pending-b"})
        self.assertEqual(trace[4]["rule_outcomes"]["activation-guard"], "violated")
        self.assertEqual(trace[5]["interaction"], "old-confirmation")
        self.assertEqual(trace[5]["effect_count"], 0)
        self.assertEqual(trace[6]["state_after"]["outcome"], "unknown")
        self.assertIsNone(trace[6]["owner_receipt"])
        self.assertEqual(trace[7]["interaction"], "read-owner-state-not-retry")
        self.assertEqual(trace[7]["state_after"]["active"], "studio-b")
        self.assertEqual(trace[7]["owner_receipt"]["status"], "committed")
        self.assertEqual(trace[8]["state_after"]["disclosure"], "revoked")
        self.assertIsNone(trace[8]["state_after"]["selected"])
        with self.assertRaisesRegex(ValueError, "stale or revoked"):
            validate_bound_input(trace[7]["generation"], trace[8]["generation"], False)
        self.assertEqual(len(FIXTURE["translations"]), 2)
        self.assertEqual({row["direction"] for row in FIXTURE["translations"]}, {"ozma-to-framework", "framework-to-ozma"})
        matrix = FIXTURE["adapter_matrix"]
        expected = {(name, direction) for name in ("html-static-form/1", "reactive-dom/1", "terminal-model/1") for direction in ("import", "export")} | {("visual-capture/1", "import")}
        self.assertTrue(expected <= {(row["adapter"], row["direction"]) for row in matrix})
        self.assertTrue(all(row["verdict"] != "admitted" for row in matrix))
        self.assertTrue(any(loss["verdict"] == "unsupported" for row in matrix for loss in row["losses"]))
        self.assertEqual(hashlib.sha256(FIXTURE_PATH.read_bytes()).hexdigest(), "f8fe548623351207c2d6899e4bf29f54418210d2251eefb77ec7fb9e48749fa3")

    def test_duplicate_dangling_stale_and_unknown_rule_inputs_refuse(self):
        duplicate = json.loads(json.dumps(FIXTURE["intent"]))
        duplicate["controls"].append(dict(duplicate["controls"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            validate_intent_references(duplicate)
        dangling = json.loads(json.dumps(FIXTURE["intent"]))
        dangling["rules"][0]["subjects"] = ["missing-subject"]
        with self.assertRaisesRegex(ValueError, "dangling"):
            validate_intent_references(dangling)
        unknown = json.loads(json.dumps(FIXTURE["intent"]))
        unknown["rules"][0]["expression"] = {"name": "not-registered", "subject": "activate-studio", "arguments": {}}
        with self.assertRaisesRegex(ValueError, "unknown predicate"):
            validate_intent_references(unknown)
        self.assertEqual(FIXTURE["negatives"][2]["expected"], "refusal")
        self.assertEqual(FIXTURE["trace"][5]["generation"], 4)
        self.assertNotEqual(FIXTURE["trace"][4]["generation"], FIXTURE["trace"][5]["generation"])
        with self.assertRaisesRegex(ValueError, "stale or revoked"):
            validate_bound_input(3, 4, True)


if __name__ == "__main__":
    unittest.main()
