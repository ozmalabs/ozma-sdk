# SPDX-License-Identifier: MIT
"""Deterministic semantic fixture oracle; not a runtime provider."""

import json
import unittest
from pathlib import Path


GOLDEN = Path(__file__).resolve().parents[2] / "golden"


def load(name):
    return json.loads((GOLDEN / name).read_text(encoding="utf-8"))


def install_lighting(data):
    setup = "not-attempted"
    installed = set()
    for name in data["order"]:
        path = data["paths"][name]
        if path["incarnation"] != data["incarnation"] or path["targets"] != [data["target"]]:
            continue
        if path["installed"]:
            installed.add(name)
        elif path["available"] and name in data["invoke_grant"]:
            setup = path["setup"] if name in data["setup_grant"] else "denied"
            if setup == "confirmed":
                installed.add(name)
    return setup, installed


def dispatch_lighting(data, installed):
    dispatch = []
    status = "unresolved"
    for name in data["order"]:
        path = data["paths"][name]
        if (
            name not in installed
            or name not in data["invoke_grant"]
            or path["incarnation"] != data["incarnation"]
            or path["targets"] != [data["target"]]
            or not path["available"]
        ):
            continue
        dispatch.append(name)
        status = path["result"]
        if status != "no-effect":
            break
    return dispatch, status


def evaluate_lighting(data, report_deadline=10):
    setup, installed = install_lighting(data)
    dispatch, status = dispatch_lighting(data, installed)

    reports = {
        event["id"]: event
        for event in data["observations"]
        if event["incarnation"] == data["incarnation"]
        and event["tick"] <= report_deadline
    }
    latest = max(reports.values(), key=lambda event: (event["tick"], event["id"]), default=None)
    return {
        "setup": setup,
        "dispatch": dispatch,
        "status": status,
        "observed": latest["state"] if latest else None,
    }


def project_desk(profile, target, *, allow_disclosure):
    if not allow_disclosure or "working_height_mm" not in profile:
        return None
    height = min(target["max_mm"], max(target["min_mm"], profile["working_height_mm"]))
    return {"target": target["id"], "height_mm": height}


def evaluate_power(data):
    required = sum(data["required_kw"].values())
    baseline = required + data["flexible_kw"] - data["solar_kw"]
    resolved = baseline
    available_wh = data["stored_wh"] - data["reserve_wh"]
    # The fixture's peak is one hour. Check reserve without rounding Wh.
    discharge_fits = (
        100 * data["discharge_kw"] * 1000
        <= available_wh * data["discharge_efficiency_percent"]
    )
    if baseline > data["limit_kw"]:
        resolved -= data["defer_kw"]
        if discharge_fits:
            resolved -= data["discharge_kw"]
    return {
        "baseline_kw": baseline,
        "resolved_kw": resolved,
        "required_kw": required,
        "status": "admissible" if resolved <= data["limit_kw"] else "unmet",
    }


def assess_approvals(data, cutoff):
    observed = {
        fact["id"]
        for fact in data["facts"]
        if fact["available_at"] <= cutoff and "purchase:a" in fact["objects"]
    }
    verdict = "satisfied" if len(observed) >= data["required_approvals"] else "unknown"
    return verdict, len(observed)


def evaluate_cutover(data):
    eligible = sorted(
        binding["id"]
        for binding in data["candidates"]
        if binding["available"]
        and binding["path"]
        and all(step["isolation"] and step["management"] for step in binding["path"])
    )
    return {
        "intent": data["intent"],
        "eligible": eligible,
        "as_applied": data["as_applied"],
        # An eligible proposal is not live evidence for its attachment.
        "current_isolation": "unknown",
    }


class LightingConformance(unittest.TestCase):
    def test_invocation_cannot_install_or_follow_a_stale_binding(self):
        data = load("core-lighting-draft.json")["base"]
        self.assertEqual((["bridge"], "acknowledged"), dispatch_lighting(data, {"bridge"}))
        _, installed = install_lighting(data)
        data["incarnation"] = "bulbs:3"
        self.assertEqual(([], "unresolved"), dispatch_lighting(data, installed))

    def test_reference_vectors(self):
        suite = load("core-lighting-draft.json")
        for case in suite["cases"]:
            with self.subTest(case=case["id"]):
                data = {**suite["base"], **case}
                data["paths"] = {
                    name: {**path, **case.get("paths", {}).get(name, {})}
                    for name, path in suite["base"]["paths"].items()
                }
                self.assertEqual(case["expected"], evaluate_lighting(data))
                data["paths"] = dict(reversed(list(data["paths"].items())))
                data["observations"] = list(reversed(data["observations"])) * 2
                self.assertEqual(case["expected"], evaluate_lighting(data))
                no_reporting = evaluate_lighting(data, report_deadline=-1)
                self.assertEqual(case["expected"]["dispatch"], no_reporting["dispatch"])
                self.assertEqual(case["expected"]["status"], no_reporting["status"])


class CrossProfileConformance(unittest.TestCase):
    def setUp(self):
        self.vectors = load("core-joins-draft.json")

    def test_personalization_exports_only_bounded_output(self):
        data = self.vectors["person"]
        results = [
            project_desk(data["profile"], target, allow_disclosure=True)
            for target in data["targets"]
        ]
        self.assertEqual(data["expected"], results)
        self.assertIsNone(project_desk(data["profile"], data["targets"][0], allow_disclosure=False))
        self.assertIsNone(project_desk({}, data["targets"][0], allow_disclosure=True))

    def test_feeder_plan_retains_required_load(self):
        data = self.vectors["energy"]
        self.assertEqual(data["expected"], evaluate_power(data))
        self.assertLessEqual(evaluate_power(data)["resolved_kw"], data["limit_kw"])
        data.update(stored_wh=4000, limit_kw=45)
        self.assertEqual("unmet", evaluate_power(data)["status"])
        self.assertEqual(47, evaluate_power(data)["resolved_kw"])

    def test_late_approval_does_not_rewrite_decision_context(self):
        data = self.vectors["institution"]
        verdict, count = assess_approvals(data, data["cutoff"])
        current_verdict, current_count = assess_approvals(data, 20)
        self.assertEqual(data["expected"], {
            "at_decision": verdict,
            "now": current_verdict,
            "visible_at_decision": count,
            "current": current_count,
        })
        data["facts"] *= 2
        self.assertEqual((verdict, count), assess_approvals(data, data["cutoff"]))

    def test_network_cutover_preserves_intent_and_requires_evidence(self):
        data = self.vectors["cutover"]
        self.assertEqual(data["expected"], evaluate_cutover(data))
        data["candidates"].reverse()
        self.assertEqual(data["expected"], evaluate_cutover(data))


if __name__ == "__main__":
    unittest.main()
