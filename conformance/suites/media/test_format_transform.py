# SPDX-License-Identifier: MIT
"""Schema and evidence semantics for the draft media profile."""
import json
from datetime import datetime, timezone
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, FormatChecker, ValidationError


SDK = Path(__file__).resolve().parents[3]
GOLDEN = SDK / "conformance/golden/media"
FORMAT_SCHEMA = json.loads((SDK / "spec/schemas/media/format-v1.schema.json").read_text())
TRANSFORM_SCHEMA = json.loads((SDK / "spec/schemas/media/transform-capability-v1.schema.json").read_text())
PLAN_SCHEMA = json.loads((SDK / "spec/schemas/media/transform-plan-v1.schema.json").read_text())


def load(name):
    return json.loads((GOLDEN / name).read_text())


def fact_satisfies(fact, expected, at):
    if fact.get("state") != "known" or fact.get("value") != expected:
        return False
    evidence = fact.get("evidence")
    if not isinstance(evidence, dict) or not evidence.get("observed_at"):
        return False
    observed = datetime.fromisoformat(evidence["observed_at"].replace("Z", "+00:00"))
    expires = evidence.get("expires_at")
    return observed <= at and (expires is None or at < datetime.fromisoformat(expires.replace("Z", "+00:00")))


def track_ids_are_unique(document):
    track_ids = [track["track_id"] for track in document.get("tracks", [])]
    return len(track_ids) == len(set(track_ids))


def predicate_satisfied(known, predicate):
    if known.get("track_kind") != predicate.get("track_kind"):
        return False
    properties = known.get("properties", {})
    return all(properties.get(name) == value for name, value in predicate.get("properties", {}).items())


def plan_connects_source_to_target(plan):
    """Check the cross-document composition that JSON Schema cannot express."""
    current = {
        "track_kind": plan["source"]["track_kind"],
        "properties": dict(plan["source"]["properties"]),
    }
    for step in plan["steps"]:
        if not predicate_satisfied(current, step["input"]):
            return False
        kind_prefix = f"{current['track_kind']}."
        output_properties = step["output"]["properties"]
        declared_effects = {}
        for effect in step["effects"]:
            name = effect["property"]
            if not name.startswith(kind_prefix):
                continue
            property_name = name[len(kind_prefix):]
            if property_name in declared_effects:
                return False
            declared_effects[property_name] = effect["effect"]
            if effect["effect"] in {"drop", "unknown"}:
                if property_name in output_properties:
                    return False
                current["properties"].pop(property_name, None)
            elif effect["effect"] == "change":
                if property_name not in output_properties:
                    return False
                if (
                    property_name in current["properties"]
                    and current["properties"][property_name] == output_properties[property_name]
                ):
                    return False
                current["properties"].pop(property_name, None)
            elif (
                effect["effect"] == "preserve"
                and property_name in output_properties
                and property_name in current["properties"]
                and current["properties"][property_name] != output_properties[property_name]
            ):
                return False
        for name, value in output_properties.items():
            if (
                name not in current["properties"] or current["properties"][name] != value
            ) and declared_effects.get(name) != "change":
                return False
        current["properties"].update(output_properties)
    return predicate_satisfied(current, plan["target"])


class MediaFormatTransform(unittest.TestCase):
    def setUp(self):
        Draft202012Validator.check_schema(FORMAT_SCHEMA)
        Draft202012Validator.check_schema(TRANSFORM_SCHEMA)
        Draft202012Validator.check_schema(PLAN_SCHEMA)
        self.format = Draft202012Validator(FORMAT_SCHEMA, format_checker=FormatChecker())
        self.transform = Draft202012Validator(TRANSFORM_SCHEMA, format_checker=FormatChecker())
        self.plan = Draft202012Validator(PLAN_SCHEMA, format_checker=FormatChecker())

    def test_hdr_format_and_unknown_facts_fixture(self):
        document = load("format-sdr-hdr-unknown.json")
        self.format.validate(document)
        at = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)
        video = next(track for track in document["tracks"] if track["kind"] == "video")
        self.assertTrue(fact_satisfies(video["hdr"]["present"], True, at))
        self.assertEqual(video["hdr"]["format"]["value"], "hdr10")
        self.assertEqual(video["hdr"]["dolby_vision_profile"], {
            "state": "unknown", "reason": "not_observed",
        })
        self.assertFalse(fact_satisfies(video["hdr"]["dolby_vision_profile"], 5, at))

    def test_dolby_vision_fixture_preserves_reported_config_and_unknown_layers(self):
        document = load("format-dolby-vision-profile5.json")
        self.format.validate(document)
        video = next(track for track in document["tracks"] if track["kind"] == "video")
        hdr = video["hdr"]

        self.assertEqual(hdr["format"]["value"], "dolby_vision")
        self.assertEqual(hdr["dolby_vision_profile"]["value"], 5)
        self.assertEqual(hdr["dolby_vision_level"]["value"], 4)
        self.assertEqual(hdr["dolby_vision_compatibility_id"]["value"], 0)
        for name in (
            "dolby_vision_profile", "dolby_vision_level",
            "dolby_vision_compatibility_id",
        ):
            self.assertEqual(hdr[name]["evidence"]["source"], "ffprobe:8.1.2")
        for name in (
            "dolby_vision_rpu_present", "dolby_vision_base_layer_present",
            "dolby_vision_enhancement_layer_present",
        ):
            self.assertEqual(hdr[name], {"state": "unknown", "reason": "not_observed"})

    def test_stale_or_future_evidence_cannot_satisfy_a_format_predicate(self):
        at = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)
        for observed, expires in (
            ("2026-12-11T00:00:00Z", "2026-12-12T00:00:00Z"),
            ("2026-12-13T00:00:00Z", None),
        ):
            fact = {"state": "known", "value": "bt2020", "evidence": {
                "basis": "probed", "source": "fixture", "observed_at": observed,
            }}
            if expires:
                fact["evidence"]["expires_at"] = expires
            self.assertFalse(fact_satisfies(fact, "bt2020", at))

    def test_known_fact_requires_provenance_and_unknown_cannot_carry_a_value(self):
        document = load("format-sdr-hdr-unknown.json")
        broken = json.loads(json.dumps(document))
        broken["tracks"][0]["width"].pop("evidence")
        with self.assertRaises(ValidationError):
            self.format.validate(broken)

    def test_track_identity_is_unique_within_a_source_revision(self):
        document = load("format-sdr-hdr-unknown.json")
        self.format.validate(document)
        self.assertTrue(track_ids_are_unique(document))

        duplicated = json.loads(json.dumps(document))
        duplicated["tracks"][1]["track_id"] = duplicated["tracks"][0]["track_id"]
        # JSON Schema describes track structure; the profile's semantic rule
        # rejects duplicate IDs even though the array items differ otherwise.
        self.format.validate(duplicated)
        self.assertFalse(track_ids_are_unique(duplicated))

        broken = json.loads(json.dumps(document))
        broken["tracks"][0]["bitrate_bps"]["value"] = 12_000_000
        with self.assertRaises(ValidationError):
            self.format.validate(broken)

    def test_conflicting_property_retains_separate_provenance_claims(self):
        document = load("format-sdr-hdr-unknown.json")
        document["tracks"][0]["color"]["primaries"] = {
            "state": "conflict",
            "claims": [
                {"value": "bt2020", "evidence": {"basis": "probed", "source": "probe-a", "observed_at": "2026-12-12T00:00:00Z"}},
                {"value": "bt709", "evidence": {"basis": "declared", "source": "provider-b", "observed_at": "2026-12-12T00:00:00Z"}},
            ],
        }
        self.format.validate(document)

        document["tracks"][0]["width"] = {
            "state": "conflict",
            "claims": [
                {"value": "3840", "evidence": {"basis": "probed", "source": "probe-a", "observed_at": "2026-12-12T00:00:00Z"}},
                {"value": 4096, "evidence": {"basis": "declared", "source": "provider-b", "observed_at": "2026-12-12T00:00:00Z"}},
            ],
        }
        with self.assertRaises(ValidationError):
            self.format.validate(document)

    def test_transform_fixture_has_bound_instance_loss_resources_and_latency(self):
        document = load("transform-color-convert.json")
        self.transform.validate(document)
        self.assertEqual(document["verification"]["status"], "locally_verified")
        self.assertTrue(document["execution_instance"])
        changed = {
            name for name, value in document["input"]["properties"].items()
            if document["output"]["properties"].get(name) != value
        }
        declared_changes = {
            row["property"].split(".")[-1]
            for row in document["effects"] if row["effect"] in {"change", "drop"}
        }
        self.assertTrue(changed)
        self.assertTrue(changed <= declared_changes)
        self.assertGreaterEqual(document["latency"]["estimate_ms"], 0)
        self.assertTrue(document["resources"])

    def test_verified_transform_requires_scope_and_evidence(self):
        document = load("transform-color-convert.json")
        broken = json.loads(json.dumps(document))
        broken["verification"].pop("scope")
        with self.assertRaises(ValidationError):
            self.transform.validate(broken)

        broken = json.loads(json.dumps(document))
        broken["execution_instance"] = ""
        with self.assertRaises(ValidationError):
            self.transform.validate(broken)

    def test_transform_plan_binds_ordered_steps_and_aggregate_budgets(self):
        capability = load("transform-color-convert.json")
        plan = {
            "schema": "org.ozma.media-transform-plan/1",
            "source": capability["input"],
            "target": capability["output"],
            "steps": [capability],
            "total_quality_loss": 0.02,
            "estimated_latency_ms": 1500,
            "total_resources": {"host:media-worker-1:cpu": 1},
        }
        self.plan.validate(plan)
        self.transform.validate(plan["steps"][0])
        self.assertTrue(plan_connects_source_to_target(plan))

        broken = json.loads(json.dumps(plan))
        broken["steps"][0].pop("execution_instance")
        with self.assertRaises(ValidationError):
            self.plan.validate(broken)

        broken = json.loads(json.dumps(plan))
        broken["total_quality_loss"] = 1.1
        with self.assertRaises(ValidationError):
            self.plan.validate(broken)

    def test_transform_plan_rejects_disconnected_steps_and_unreached_target(self):
        capability = load("transform-color-convert.json")
        plan = {
            "schema": "org.ozma.media-transform-plan/1",
            "source": capability["input"],
            "target": capability["output"],
            "steps": [capability, json.loads(json.dumps(capability))],
            "total_quality_loss": 0.02,
            "estimated_latency_ms": 3000,
            "total_resources": {"host:media-worker-1:cpu": 1},
        }
        second_step = plan["steps"][1]
        second_step["input"] = json.loads(json.dumps(capability["output"]))
        for effect in second_step["effects"]:
            if effect["property"] in {
                "video.color_primaries", "video.matrix_coefficients",
            }:
                effect["effect"] = "preserve"
                effect["quality_loss"] = "none"
                effect.pop("quality_loss_bound", None)
        self.plan.validate(plan)
        self.assertTrue(plan_connects_source_to_target(plan))

        disconnected = json.loads(json.dumps(plan))
        disconnected["steps"][1]["input"]["properties"]["color_primaries"] = "bt709"
        self.assertFalse(plan_connects_source_to_target(disconnected))

        wrong_target = json.loads(json.dumps(plan))
        wrong_target["target"]["properties"]["color_primaries"] = "display_p3"
        self.assertFalse(plan_connects_source_to_target(wrong_target))

        missing_changed_fact = json.loads(json.dumps(plan))
        missing_changed_fact["steps"][0]["output"]["properties"].pop("color_primaries")
        self.assertFalse(plan_connects_source_to_target(missing_changed_fact))

        dropped_but_present = json.loads(json.dumps(plan))
        next(effect for effect in dropped_but_present["steps"][0]["effects"]
             if effect["property"] == "video.color_primaries")["effect"] = "drop"
        self.assertFalse(plan_connects_source_to_target(dropped_but_present))

        direct = json.loads(json.dumps(plan))
        direct["steps"] = []
        direct["target"] = json.loads(json.dumps(direct["source"]))
        self.assertTrue(plan_connects_source_to_target(direct))
        direct["target"]["properties"]["codec"] = "av1"
        self.assertFalse(plan_connects_source_to_target(direct))


if __name__ == "__main__":
    unittest.main()
