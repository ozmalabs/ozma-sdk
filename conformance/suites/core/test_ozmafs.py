# SPDX-License-Identifier: MIT
import base64
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry, Resource

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
from storage_reference import Collection, Refused


SPEC = Path(__file__).resolve().parents[3] / "spec"
CONTRACT_SCHEMA = json.loads((SPEC / "schemas/core/service-contract-v1.schema.json").read_text())
REFERENCE_SCHEMA = json.loads((SPEC / "schemas/core/storage-reference-v1.schema.json").read_text())
REGISTRY = Registry().with_resource(REFERENCE_SCHEMA["$id"], Resource.from_contents(REFERENCE_SCHEMA))


def load_contract(name):
    return json.loads((SPEC / "contracts" / f"{name}-draft-1.json").read_text())


class OzmaFsContracts(unittest.TestCase):
    def test_collection_authorization_requires_exact_true(self):
        for malformed in ("true", 1, None):
            with self.subTest(authorization=malformed):
                store = Collection(lambda *_: malformed, lambda _: "epoch-1")
                with self.assertRaisesRegex(Refused, "denied"):
                    store.check("caller", "read", "item")

    def test_page_visibility_and_cursor_rechecks_require_exact_true(self):
        authorization = {"read": True}
        def authorize(_caller, operation, _item):
            return authorization.get(operation, True)

        store = Collection(authorize, lambda _: "epoch-1")
        store.heads["item"] = "r1"
        store.values["item", "r1"] = ("text/plain", "value")
        store.heads["item-2"] = "r2"
        store.values["item-2", "r2"] = ("text/plain", "value-2")
        first, cursor = store.page("caller", None)
        self.assertEqual(first, (("item", "r1"),))
        self.assertIsNotNone(cursor)

        for malformed in ("true", 1, None):
            with self.subTest(cursor_authorization=malformed):
                authorization["read"] = malformed
                with self.assertRaisesRegex(Refused, "cursor_invalid"):
                    store.page("caller", None, cursor=cursor)

        authorization["read"] = "true"
        self.assertEqual(store.page("caller", None), ((), None))

    def test_contracts_use_the_native_service_schema(self):
        for name in ("git-graph", "item-store", "item-catalog", "storage-open"):
            with self.subTest(name=name):
                Draft202012Validator(CONTRACT_SCHEMA).validate(load_contract(name))

    def test_open_modes_bind_the_initial_revision_and_position(self):
        operation = load_contract("storage-open")["operations"]["open"]
        target = {
            "schema": "org.ozma.storage-reference/1", "authority": "mesh", "collection": "project",
            "item": "notes", "selection": {"kind": "head"},
        }
        pinned = target | {"selection": {"kind": "revision", "revision": "r1"}}
        validator = Draft202012Validator(operation["input"], registry=REGISTRY)
        request = {"requestId": "open-1", "target": target, "mode": "follow"}
        validator.validate(request)
        validator.validate(request | {"target": pinned, "mode": "pinned"})
        for invalid in (request | {"mode": "pinned"}, request | {"target": pinned}):
            with self.assertRaises(ValidationError):
                validator.validate(invalid)
        validator = Draft202012Validator(operation["output"], registry=REGISTRY, format_checker=FormatChecker())
        result = {"handle": "h1", "initial": pinned, "position": "p1", "expiresAt": "2030-01-01T00:00:00Z"}
        validator.validate(result)
        with self.assertRaises(ValidationError) as invalid:
            validator.validate(result | {"expiresAt": "yesterday"})
        self.assertEqual(invalid.exception.validator, "format")
        with self.assertRaises(ValidationError):
            validator.validate(result | {"initial": target})
        del result["position"]
        with self.assertRaises(ValidationError):
            validator.validate(result)

    def test_inline_item_and_create_precondition(self):
        validator = Draft202012Validator(load_contract("item-store")["operations"]["commit"]["input"])
        request = {
            "item": "attachment", "requestId": "write-1", "expectedRevision": None,
            "mediaType": "application/octet-stream", "encoding": "base64", "value": "AAE=",
        }
        validator.validate(request)
        for change in ({"value": "bad!"}, {"value": "AAF="}, {"value": "AAE=\n"}, {"expectedRevision": ""}):
            with self.assertRaises(ValidationError):
                validator.validate(request | change)

    def test_catalog_can_exhaust_a_partial_query(self):
        validator = Draft202012Validator(load_contract("item-catalog")["operations"]["search"]["output"])
        result = {"snapshot": "s1", "coverage": "partial", "hits": [], "nextCursor": None}
        validator.validate(result)
        del result["coverage"]
        with self.assertRaises(ValidationError):
            validator.validate(result)

    def test_recorded_commit_rejections_are_returnable_by_lookup(self):
        operations = load_contract("item-store")["operations"]
        for outcome in ("stale_revision", "quota"):
            with self.subTest(outcome=outcome):
                for operation in ("commit", "lookupReceipt"):
                    validator = Draft202012Validator(operations[operation]["failures"][outcome])
                    validator.validate(None)
                    with self.assertRaises(ValidationError):
                        validator.validate({"revision": "unexpected-success"})

    def test_git_ref_payload_rejects_invalid_names(self):
        operations = load_contract("git-graph")["operations"]
        resolve = Draft202012Validator(operations["resolveRef"]["input"])
        advance = Draft202012Validator(operations["advanceBranch"]["input"])
        request = {"requestId": "advance-1", "ref": "refs/heads/main", "expected": "sha1:" + "a" * 40,
                   "target": "sha1:" + "b" * 40}
        resolve.validate(request["ref"])
        advance.validate(request)
        for invalid in ("../../config", "a..b", "x.lock", "folder/.hidden", "x\n", "x@{0}", "x/",
                        "x//y", "x.", "/x", "x~", "x^", "x:", "x?", "x*"):
            ref = "refs/heads/" + invalid
            with self.subTest(ref=ref):
                with self.assertRaises(ValidationError):
                    resolve.validate(ref)
                with self.assertRaises(ValidationError):
                    advance.validate(request | {"ref": ref})

    def test_storage_reads_require_canonical_base64(self):
        for name, operation, field, envelope in (
            ("git-graph", "readObject", "bodyBase64", {"kind": "blob"}),
            ("storage-open", "read", "valueBase64", {"revision": "r1", "mediaType": "text/plain"}),
        ):
            validator = Draft202012Validator(load_contract(name)["operations"][operation]["output"])
            for good in ("", "AA==", "AAE=", "AAEC"):
                validator.validate(envelope | {field: good})
            for bad in ("AB==", "AAF=", "AAE=\n"):
                with self.subTest(contract=name, value=bad):
                    errors = list(validator.iter_errors(envelope | {field: bad}))
                    self.assertEqual([(error.validator, list(error.path)) for error in errors],
                                     [("pattern", [field])])

    def test_merge_bases_does_not_attach_bases_to_unknown_result(self):
        operation = load_contract("git-graph")["operations"]["mergeBases"]
        validator = Draft202012Validator(operation["output"])
        validator.validate({"status": "unknown"})
        validator.validate({"status": "complete", "bases": []})
        base = "sha1:" + "a" * 40
        validator.validate({"status": "complete", "bases": [base]})
        with self.assertRaises(ValidationError) as invalid:
            validator.validate({"status": "unknown", "bases": [base]})
        self.assertEqual(invalid.exception.validator, "oneOf")

    def test_observation_wire_results_and_terminal_dispositions(self):
        operation = load_contract("storage-open")["operations"]["observe"]
        output = Draft202012Validator(operation["output"])
        output.validate({"position": "p1", "revision": None})
        output.validate({"position": "p2", "revision": "r2"})
        for code in ("gap", "denied", "closed"):
            with self.subTest(code=code):
                failure = Draft202012Validator(operation["failures"][code])
                failure.validate(None)
                with self.assertRaises(ValidationError) as invalid:
                    failure.validate({"position": "p2", "revision": "r2"})
                self.assertEqual(invalid.exception.validator, "type")

    @unittest.skipUnless(shutil.which("git"), "requires native Git")
    def test_git_merge_preserves_ordered_parents_and_pinned_objects(self):
        operations = load_contract("git-graph")["operations"]
        with tempfile.TemporaryDirectory() as repo:
            def git(*args, input_bytes=None):
                return subprocess.run(
                    ["git", "-C", repo, "-c", "user.name=Ozma", "-c", "user.email=ozma@example.invalid", *args],
                    input=input_bytes, capture_output=True, check=True,
                ).stdout

            git("init", "--quiet", "--object-format=sha1", "--initial-branch=main")
            tree = git("mktree", input_bytes=b"").decode().strip()

            def commit(message, *parents):
                command = ["-c", "commit.gpgsign=false", "commit-tree", tree]
                for parent in parents:
                    command.extend(("-p", parent))
                return git(*command, input_bytes=f"{message}\n".encode()).decode().strip()

            base = commit("base")
            left = commit("left", base)
            right = commit("right", base)
            merged = commit("merge left", left, right)
            git("update-ref", "refs/heads/main", left)
            Draft202012Validator(operations["resolveRef"]["output"]).validate(f"sha1:{left}")
            git("update-ref", "refs/heads/main", merged, left)
            self.assertEqual(git("rev-parse", "refs/heads/main").decode().strip(), merged)
            body = git("cat-file", "commit", merged)
            observed = {"kind": "commit", "bodyBase64": base64.b64encode(body).decode()}
            Draft202012Validator(operations["readObject"]["output"]).validate(observed)
            self.assertEqual([line[7:].decode() for line in body.splitlines() if line.startswith(b"parent ")],
                             [left, right])
            self.assertIn(f"parent {base}\n".encode(), git("cat-file", "commit", left))
            bases = git("merge-base", "--all", left, right).decode().splitlines()
            self.assertEqual(bases, [base])
            validator = Draft202012Validator(operations["mergeBases"]["output"])
            validator.validate({"status": "complete", "bases": [f"sha1:{oid}" for oid in bases]})
            other_merge = commit("merge right", right, left)
            bases = git("merge-base", "--all", merged, other_merge).decode().splitlines()
            self.assertEqual(set(bases), {left, right})
            validator.validate({"status": "complete", "bases": [f"sha1:{oid}" for oid in bases]})
            validator.validate({"status": "unknown"})
            with self.assertRaises(ValidationError):
                validator.validate({"status": "unknown", "bases": []})
