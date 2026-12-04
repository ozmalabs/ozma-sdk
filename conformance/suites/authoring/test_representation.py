# SPDX-License-Identifier: MIT
"""Portable examples of selecting a representation under a pinned policy."""

import copy
import runpy
import unittest
from pathlib import Path


SDK = Path(__file__).resolve().parents[3]
AUTHORING = runpy.run_path(str(SDK / "tools" / "validate-authoring.py"))


def select_window(document, window, capabilities, assessed):
    """Evaluate target assessments; layout/semantic analysis is supplied by the renderer."""
    base_widgets = document["windows"][window]["widgets"]
    required = set(document["windows"][window].get("required_semantics", []))
    for key in base_widgets:
        widget = document["widgets"][key]
        binding_ids = [widget["binding"].get("source")]
        binding_ids.extend(action["key"] for action in widget.get("actions", []))
        required.update(
            f"binding:{binding_id}"
            for binding_id in binding_ids
            if binding_id is not None
            and document.get("bindings", {}).get(binding_id, {}).get("required", True)
        )

    representation = document.get("representation", {})
    variants = representation.get("variants", {})
    order = representation.get("fallback_order", sorted(variants))
    candidates = [(None, base_widgets)]
    candidates.extend(
        (key, variants[key]["widgets"])
        for key in order
        if variants[key]["window"] == window
        and set(variants[key].get("requires", [])) <= capabilities
    )

    residuals = {}
    for variant, widgets in candidates:
        assessment = assessed.get(variant)
        if assessment is None:
            residuals[variant] = {"unassessed": True}
            continue
        missing = sorted(required - set(assessment))
        if missing:
            residuals[variant] = {"missing_semantics": missing}
            continue
        return {
            "status": "selected",
            "variant": variant,
            "widgets": widgets,
            "assessment": sorted(assessment),
            "residuals": residuals,
        }
    return {"status": "unresolved", "residuals": residuals}


class RepresentationConformance(unittest.TestCase):
    def setUp(self):
        self.app = AUTHORING["load"](SDK / "examples" / "authoring" / "hall-controls.json")

    def test_shared_package_vectors(self):
        vectors = AUTHORING["load"](SDK / "conformance" / "golden" / "authoring-package-draft.json")
        for vector in vectors:
            with self.subTest(vector=vector["name"]):
                document = AUTHORING["load"](SDK / "examples" / "authoring" / f"{vector['example']}.json")
                if "path" in vector:
                    *parents, key = vector["path"]
                    container = document
                    for parent in parents:
                        container = container[parent]
                    container[key] = vector["value"]
                errors = AUTHORING["validate"](document)
                actual = "valid"
                if errors:
                    actual = "schema" if errors[0].startswith("$") else "reference"
                self.assertEqual(vector["expected"], actual, errors)

    def test_base_only_accepts_distinct_renderer_implementations(self):
        del self.app["representation"]
        self.assertEqual([], AUTHORING["validate"](self.app))
        compact = {None: {"binding:hall-state", "layout:single-line"}}
        desktop = {None: {"binding:hall-state", "layout:table"}}
        compact_result = select_window(self.app, "overview", {"display.text"}, compact)
        desktop_result = select_window(self.app, "overview", {"display.table"}, desktop)
        self.assertEqual("selected", compact_result["status"])
        self.assertEqual("selected", desktop_result["status"])
        self.assertEqual(compact_result["widgets"], desktop_result["widgets"])
        self.assertNotEqual(compact_result["assessment"], desktop_result["assessment"])
        self.assertIsNone(compact_result["variant"])

    def test_explicit_fallback_and_default_are_deterministic(self):
        assessed = {None: [], "compact-overview": ["binding:hall-state"]}
        expected = {
            "status": "selected",
            "variant": "compact-overview",
            "widgets": ["summary"],
            "assessment": ["binding:hall-state"],
            "residuals": {None: {"missing_semantics": ["binding:hall-state"]}},
        }
        self.assertEqual(expected, select_window(self.app, "overview", {"display.text"}, assessed))
        del self.app["representation"]["fallback_order"]
        self.assertEqual(expected, select_window(self.app, "overview", {"display.text"}, assessed))
        self.app["representation"]["fallback_order"] = []
        self.assertEqual("unresolved", select_window(self.app, "overview", {"display.text"}, assessed)["status"])

    def test_cannot_fallback_across_windows_or_lose_required_action(self):
        assessed = {None: ["binding:hall-state"], "compact-overview": ["binding:hall-state"]}
        expected = {"status": "unresolved", "residuals": {None: {"missing_semantics": ["binding:toggle-hall"]}}}
        self.assertEqual(expected, select_window(self.app, "main", {"display.text"}, assessed))
        self.app["representation"]["variants"]["compact-overview"]["window"] = "main"
        result = select_window(self.app, "main", {"display.text"}, assessed)
        self.assertEqual("unresolved", result["status"])
        self.assertEqual({"missing_semantics": ["binding:toggle-hall"]}, result["residuals"]["compact-overview"])

    def test_declared_meaning_and_unassessed_output(self):
        self.app["windows"]["overview"]["required_semantics"] = ["status:distinguish-unknown-from-off"]
        self.assertEqual([], AUTHORING["validate"](self.app))
        result = select_window(self.app, "overview", {"display.text"}, {None: ["binding:hall-state"]})
        self.assertEqual("unresolved", result["status"])
        self.assertEqual({"unassessed": True}, result["residuals"]["compact-overview"])
        self.assertEqual(
            {"missing_semantics": ["status:distinguish-unknown-from-off"]},
            result["residuals"][None],
        )

    def test_authoring_rejects_broken_references(self):
        for edit, message in (
            (lambda app: app["representation"]["variants"]["compact-overview"].update(window="missing"), "existing app window"),
            (lambda app: app["representation"].update(fallback_order=["missing"]), "unknown variant"),
            (lambda app: app["windows"]["main"].update(widgets=["missing"]), "unknown widget"),
            (lambda app: app["bindings"]["toggle-hall"].update(kind="read"), "no intent binding"),
        ):
            with self.subTest(message=message):
                case = copy.deepcopy(self.app)
                edit(case)
                self.assertTrue(any(message in error for error in AUTHORING["validate"](case)))
