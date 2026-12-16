# SPDX-License-Identifier: MIT
"""Small independent reference semantics for Interface Intent draft 1."""
import json
import unittest

SATISFIED, VIOLATED, UNKNOWN = "satisfied", "violated", "unknown"


def combine_all(results):
    if VIOLATED in results:
        return VIOLATED
    if UNKNOWN in results or not results:
        return UNKNOWN
    return SATISFIED


def combine_any(results):
    if SATISFIED in results:
        return SATISFIED
    if UNKNOWN in results or not results:
        return UNKNOWN
    return VIOLATED


def evaluate_expression(expression, witnesses):
    if "all" in expression:
        return combine_all([evaluate_expression(child, witnesses) for child in expression["all"]])
    if "any" in expression:
        return combine_any([evaluate_expression(child, witnesses) for child in expression["any"]])
    return witnesses.get((expression["name"], expression["subject"]), UNKNOWN)


def evaluate_condition(condition, snapshot):
    if condition is None:
        return True
    if condition["snapshot_field"] not in snapshot:
        return None
    actual = snapshot[condition["snapshot_field"]]
    if condition["operator"] == "equals":
        return actual == condition["value"]
    if condition["operator"] == "not-equals":
        return actual != condition["value"]
    return None


def evaluate_rule(rule, snapshot, witnesses):
    active = evaluate_condition(rule.get("condition"), snapshot)
    if active is False:
        return "inactive", "not_applicable"
    if active is None:
        return "unknown", UNKNOWN
    return "active", evaluate_expression(rule["expression"], witnesses)


def may_admit(rule_results):
    return all(condition == "inactive" or
               (outcome == SATISFIED or rule.get("strength") != "must")
               for rule, (condition, outcome) in rule_results)


def verify_downgrade(original, downgraded):
    required = {rule["id"] for rule in original.get("rules", []) if rule.get("strength") == "must"}
    received = {rule.get("id"): rule for rule in downgraded.get("rules", [])}
    for rule_id in required:
        if rule_id not in received or received[rule_id].get("strength") != "must":
            raise ValueError(f"mandatory guard lost: {rule_id}")


class InterfaceIntentI1(unittest.TestCase):
    def test_all_any_unknown_and_unassessed_witness_semantics(self):
        leaf = lambda name: {"name": name, "subject": "stop", "arguments": {}}
        witnesses = {("zero-navigation", "stop"): SATISFIED,
                     ("visible-target", "stop"): UNKNOWN,
                     ("fallback-target", "stop"): SATISFIED}
        self.assertEqual(evaluate_expression({"all": [leaf("zero-navigation"), leaf("visible-target")]}, witnesses), UNKNOWN)
        self.assertEqual(evaluate_expression({"all": [leaf("fallback-target"), leaf("zero-navigation")]}, witnesses), SATISFIED)
        self.assertEqual(evaluate_expression({"any": [leaf("visible-target"), leaf("fallback-target")]}, witnesses), SATISFIED)
        self.assertEqual(evaluate_expression({"any": [leaf("visible-target"), leaf("zero-navigation")]}, witnesses), SATISFIED)
        self.assertEqual(evaluate_expression(leaf("never-assessed"), witnesses), UNKNOWN)
        self.assertEqual(combine_all([SATISFIED, VIOLATED, UNKNOWN]), VIOLATED)
        self.assertEqual(combine_any([VIOLATED, UNKNOWN]), UNKNOWN)

    def test_inactive_unknown_and_mandatory_conditions_fail_closed(self):
        rule = {"strength": "must", "condition": {"snapshot_field": "enabled", "operator": "equals", "value": True},
                "expression": {"name": "guard", "subject": "stop", "arguments": {}}}
        inactive = evaluate_rule(rule, {"enabled": False}, {})
        unknown = evaluate_rule(rule, {}, {})
        active = evaluate_rule(rule, {"enabled": True}, {})
        self.assertEqual(inactive, ("inactive", "not_applicable"))
        self.assertEqual(unknown, ("unknown", UNKNOWN))
        self.assertEqual(active, ("active", UNKNOWN))
        self.assertFalse(may_admit([(rule, unknown)]))
        self.assertFalse(may_admit([(rule, active)]))
        self.assertTrue(may_admit([(rule, inactive)]))

    def test_opaque_contract_fields_survive_both_revision_round_trips(self):
        record = {"schema": "org.ozma.interface-intent/1", "revision": "r2",
                  "rules": [{"id": "guard", "strength": "must", "extensions": {"future": [1, {"x": True}]}}],
                  "unknown_optional": {"vendor": "opaque"}}
        for _direction in ("draft-to-new", "new-to-draft"):
            decoded = json.loads(json.dumps(record, separators=(",", ":")))
            encoded = json.dumps(decoded, separators=(",", ":"))
            self.assertEqual(json.loads(encoded), record)
        record["rules"][0]["strength"] = "must"
        downgraded = json.loads(json.dumps(record))
        downgraded["rules"][0].pop("strength")
        with self.assertRaisesRegex(ValueError, "mandatory guard lost: guard"):
            verify_downgrade(record, downgraded)


if __name__ == "__main__":
    unittest.main()
