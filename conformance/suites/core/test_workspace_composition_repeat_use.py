# SPDX-License-Identifier: MIT
"""Offline fixture experiments; no renderer, broker, or runtime is exercised."""
import json
from pathlib import Path
import unittest
import sys

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = json.loads((ROOT / "conformance/golden/workspace-composition-repeat-use.json").read_text())
sys.path.insert(0, str(Path(__file__).resolve().parent))
from workspace_repeat_use import WorkspaceRepeatUse


def compose(source, view, required_roles):
    """Generic role matching; deliberately has no endpoint-pair table."""
    shared = set(source["roles"]) & set(view["roles"])
    missing = sorted(set(required_roles) - shared)
    actions = sorted(source.get("actions", ())) if "named-actions" in shared else []
    return {"accepted": not missing, "missing": missing, "actions": actions,
            "source": source["id"], "view": view["id"]}


class WorkspaceCompositionRepeatUse(unittest.TestCase):
    def test_unseen_endpoints_compose_from_frozen_roles_without_pair_glue(self):
        spec = FIXTURE["compatibility"]
        self.assertEqual(spec["pairSpecificRules"], [])
        self.assertEqual(spec["resolverEditsAfterFreeze"], 0)
        self.assertEqual(spec["endpointGlueEditsAfterFreeze"], 0)
        self.assertEqual(spec["promptOrAssetEditsAfterFreeze"], 0)
        self.assertEqual(len(spec["sources"]), 2)
        self.assertEqual(len(spec["views"]), 2)
        held_out = {tuple(pair) for pair in spec["heldOutPairs"]}
        self.assertEqual(len(held_out), 2)
        for source in spec["sources"]:
            for view in spec["views"]:
                result = compose(source, view, spec["requiredRoles"])
                self.assertTrue(result["accepted"], (source["id"], view["id"], result))
                self.assertEqual(result["source"], source["id"])
                self.assertEqual(result["view"], view["id"])
                self.assertEqual(result["missing"], [])
        for source_id, view_id in held_out:
            source = next(row for row in spec["sources"] if row["id"] == source_id)
            view = next(row for row in spec["views"] if row["id"] == view_id)
            self.assertTrue(compose(source, view, spec["requiredRoles"])["accepted"])

    def test_endpoint_labels_and_implementations_can_change_without_mapping(self):
        spec = FIXTURE["compatibility"]
        source = dict(spec["sources"][0], id="unseen-process-x", implementation="unknown-proc-z",
                      labels=["Moniker", "Pulse", "Permitted command"])
        view = dict(spec["views"][1], id="unseen-arena-y", implementation="unknown-scene-z",
                    labels=["Object", "Now", "History", "Do"])
        result = compose(source, view, spec["requiredRoles"])
        self.assertTrue(result["accepted"])
        self.assertEqual(result["actions"], ["stop"])

    def test_missing_obligation_is_explicit_gap_not_invented_action(self):
        negative = FIXTURE["compatibility"]["negativeControl"]
        source = dict(FIXTURE["compatibility"]["sources"][0])
        source["roles"] = [role for role in source["roles"] if role != negative["removeRole"]]
        result = compose(source, FIXTURE["compatibility"]["views"][0],
                         FIXTURE["compatibility"]["requiredRoles"])
        self.assertFalse(result["accepted"])
        self.assertEqual(result["missing"], ["named-actions"])
        self.assertEqual(result["actions"], [])
        self.assertTrue(negative["retainInspect"])
        self.assertFalse(negative["offerUnsupportedActions"])

    def test_counted_provider_executes_each_repeat_use_trace(self):
        scenarios = {
            "safeDefault": "safe_default",
            "warm": "warm_after_teardown",
            "afterRestart": "after_restart",
            "unrelatedChanged": "unrelated_edit",
            "incompatibleChanged": "incompatible_change",
            "lostReply": "lost_reply",
            "unsafeToTry": "unsafe_to_try",
        }
        for fixture_name, method_name in scenarios.items():
            with self.subTest(path=fixture_name):
                provider = WorkspaceRepeatUse()
                trace = getattr(provider, method_name)()
                expected = FIXTURE["repeatUse"][fixture_name]
                for actual_key, expected_key in (
                    ("supports_probes", "supportsProbes"),
                    ("plan_searches", "planSearches"),
                    ("setup_operations", "setupOperations"),
                    ("serial_round_trips", "serialRoundTrips"),
                    ("effects", "effects"),
                    ("restarts", "restarts"),
                ):
                    self.assertEqual(getattr(trace, actual_key), expected[expected_key])
                self.assertEqual(trace.receiver_output.split(":")[0], expected["receiverOutput"].split(":")[0])
        active_provider = WorkspaceRepeatUse()
        active_provider.owner.active = True
        trace = active_provider.active()
        expected = FIXTURE["repeatUse"]["active"]
        self.assertEqual(trace.setup_operations, expected["setupOperations"])
        self.assertEqual(trace.serial_round_trips, expected["serialRoundTrips"])
        self.assertEqual(trace.effects, expected["effects"])

    def test_repeat_use_paths_have_bounded_counted_work(self):
        paths = FIXTURE["repeatUse"]
        self.assertEqual(set(paths), {"safeDefault", "warm", "afterRestart", "active", "unrelatedChanged",
                                     "incompatibleChanged", "lostReply", "unsafeToTry"})
        for name, event in paths.items():
            with self.subTest(path=name):
                for counter in ("supportsProbes", "planSearches", "setupOperations",
                                "serialRoundTrips", "effects", "restarts"):
                    self.assertIsInstance(event[counter], int)
                    self.assertGreaterEqual(event[counter], 0)
                self.assertTrue(event["receiverOutput"])
        for name in ("safeDefault", "warm"):
            self.assertEqual(paths[name]["supportsProbes"], 0)
            self.assertEqual(paths[name]["planSearches"], 0)
        self.assertEqual(paths["active"]["restarts"], 0)
        self.assertEqual(paths["active"]["effects"], 0)
        self.assertEqual(paths["active"]["serialRoundTrips"], 0)
        self.assertEqual(paths["unrelatedChanged"]["planSearches"], 0)
        self.assertEqual(paths["incompatibleChanged"]["planSearches"], 1)
        self.assertEqual(paths["incompatibleChanged"]["receiverOutput"], "explicit-gap-no-effect")
        self.assertEqual(paths["unsafeToTry"]["effects"], 0)
        self.assertEqual(paths["unsafeToTry"]["receiverOutput"], "refused-stale-target")

    def test_lost_reply_reconciles_owner_operation_without_duplicate_effect(self):
        event = FIXTURE["repeatUse"]["lostReply"]
        self.assertEqual(event["operation"], "reconcile-same-operation-id")
        self.assertEqual(event["effects"], 1)
        self.assertEqual(event["restarts"], 0)
        self.assertEqual(event["receiverOutput"], "one-correlated-receipt")
        self.assertGreaterEqual(event["serialRoundTrips"], 1)

    def test_fixture_labels_are_offline_not_runtime_evidence(self):
        self.assertEqual(FIXTURE["evidenceClass"], "offline-fixture")
        self.assertTrue(any("synthetic test-oracle" in row for row in FIXTURE["limitations"]))
        self.assertTrue(any("does not establish authentication" in row for row in FIXTURE["limitations"]))


if __name__ == "__main__":
    unittest.main()
