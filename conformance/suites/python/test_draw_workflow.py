# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.draw_workflow import execute, plan


class DrawWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "workflow.db"
        self.doc = {
            "profile": "workflow",
            "nodes": [
                {
                    "id": "a",
                    "label": "Add",
                    "semantic": {
                        "type": "number",
                        "resource": "local",
                        "revision": 1,
                        "properties": {"value": 4},
                    },
                },
                {
                    "id": "b",
                    "label": "Use",
                    "semantic": {
                        "type": "number",
                        "resource": "local",
                        "revision": 1,
                        "properties": {},
                    },
                },
            ],
            "edges": [
                {"id": "e", "from": "a", "to": "b", "label": "then", "semantic": {}}
            ],
            "ink": [],
        }

    def test_plan_flat_profile_document(self):
        a = plan(self.doc)
        other = dict(self.doc, ink=[{"x": 20, "color": "red"}])
        self.assertEqual(a["digest"], plan(other)["digest"])
        changed = dict(
            self.doc,
            nodes=[dict(self.doc["nodes"][0], label="Changed"), self.doc["nodes"][1]],
        )
        self.assertNotEqual(a["digest"], plan(changed)["digest"])
        self.assertEqual(a["order"], ["a", "b"])
        with self.assertRaises(ValueError):
            plan(dict(self.doc, profile="other"))

    def test_rejects_blank_ids_and_duplicate_pairs(self):
        with self.assertRaises(ValueError):
            plan(
                dict(
                    self.doc,
                    nodes=[dict(self.doc["nodes"][0], id=" "), self.doc["nodes"][1]],
                )
            )
        duplicate = dict(
            self.doc, edges=self.doc["edges"] + [dict(self.doc["edges"][0], id="e2")]
        )
        with self.assertRaises(ValueError):
            plan(duplicate)

    def test_approval_execution_replay_and_changed_intent(self):
        digest = plan(self.doc)["digest"]
        calls = []
        approvals = []
        handlers = {
            "a": lambda: calls.append(3) or True,
            "b": lambda: calls.append(4) or True,
        }
        auth = lambda node, d: approvals.append((node, d)) or True
        execute(
            self.path,
            "run",
            self.doc,
            expected_digest=digest,
            handlers=handlers,
            authorize=auth,
        )
        self.assertEqual(calls, [3, 4])
        self.assertEqual([x[0] for x in approvals], ["a", "b"])
        execute(
            self.path,
            "run",
            self.doc,
            expected_digest=digest,
            handlers=handlers,
            authorize=auth,
        )
        self.assertEqual(calls, [3, 4])
        altered = dict(
            self.doc,
            nodes=[dict(self.doc["nodes"][0], label="Changed"), self.doc["nodes"][1]],
        )
        with self.assertRaises(ValueError):
            execute(
                self.path,
                "run",
                altered,
                expected_digest=plan(altered)["digest"],
                handlers=handlers,
                authorize=auth,
            )

    def test_unauthorized_and_cycle_and_crash(self):
        digest = plan(self.doc)["digest"]
        calls = []
        with self.assertRaises(PermissionError):
            execute(
                self.path,
                "no",
                self.doc,
                expected_digest=digest,
                handlers={"a": lambda: calls.append("a") or True, "b": lambda: True},
                authorize=lambda n, d: False,
            )
        self.assertEqual(calls, [])
        cycle = dict(
            self.doc,
            edges=[
                self.doc["edges"][0],
                {"id": "f", "from": "b", "to": "a", "label": "", "semantic": {}},
            ],
        )
        with self.assertRaises(ValueError):
            plan(cycle)
        for run_id in ("", "  "):
            with self.assertRaises(ValueError):
                execute(
                    self.path,
                    run_id,
                    self.doc,
                    expected_digest=digest,
                    handlers={"a": lambda: True, "b": lambda: True},
                    authorize=lambda n, d: True,
                )

        def crash():
            raise RuntimeError("crash")

        with self.assertRaises(RuntimeError):
            execute(
                self.path,
                "crash",
                self.doc,
                expected_digest=digest,
                handlers={"a": crash, "b": lambda: True},
                authorize=lambda n, d: True,
            )
        self.assertEqual(
            execute(
                self.path,
                "crash",
                self.doc,
                expected_digest=digest,
                handlers={"a": lambda: True, "b": lambda: True},
                authorize=lambda n, d: True,
            )["a"],
            "running",
        )


if __name__ == "__main__":
    unittest.main()
