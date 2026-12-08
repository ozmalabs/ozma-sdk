# SPDX-License-Identifier: MIT
import copy
import json
import unittest
from importlib.resources import files
from pathlib import Path

from jsonschema import Draft202012Validator
from ozma_sdk import inference_contract as contract

ASSETS = files("ozma_sdk").joinpath("contracts", "inference")
VECTORS = json.loads(ASSETS.joinpath("conformance-vectors.json").read_text(encoding="utf-8"))
SCHEMAS = {
    name: json.loads(ASSETS.joinpath(f"{name}.schema.json").read_text(encoding="utf-8"))
    for name in ("request", "result")
}


def result_for(request, status="complete", answer="work-1 is queued.", evidence_refs=()):
    return {
        "schema": contract.RESULT_SCHEMA,
        "request_id": request["request_id"],
        "request_digest": contract.request_digest(request),
        "view_digest": request["view"]["digest"],
        "status": status,
        "fulfillment_mode": "graph_only",
        "answer": answer,
        "evidence_refs": list(evidence_refs),
        "usage": {"model_calls": 0, "cost_microusd": 0, "elapsed_ms": 20},
    }


class InferenceContract(unittest.TestCase):
    def setUp(self):
        self.request = copy.deepcopy(VECTORS["request"])

    def test_packaged_contracts_match_authoritative_sources(self):
        canonical = Path(__file__).resolve().parents[3] / "spec/contracts"
        package = ASSETS.parent
        for path in ("repository-context-draft-1.json", "inference/request.schema.json",
                     "inference/result.schema.json", "inference/conformance-vectors.json"):
            with self.subTest(path=path):
                self.assertEqual(package.joinpath(*path.split("/")).read_bytes(),
                                 (canonical / path).read_bytes())

    def test_schemas_and_pinned_digests(self):
        self.assertEqual(VECTORS["fixture_schema"], "ozagia.ozma.inference.conformance.v1")
        self.assertEqual(VECTORS["contract_version"], "1")
        self.assertEqual(self.request["schema"], contract.REQUEST_SCHEMA)
        self.assertEqual(self.request["view"]["schema"], contract.GRAPH_VIEW_SCHEMA)
        self.assertEqual(contract.validate_request(self.request), self.request)
        pinned = "0e8bcc75b7e57ee8b9bf2c6d1c2db3c508abe7e285c64ee55a0585d16fc8de72"
        self.assertEqual(VECTORS["expected_request_digest"], pinned)
        self.assertEqual(contract.request_digest(self.request), pinned)
        for name, identifier in (("request", contract.REQUEST_SCHEMA),
                                 ("result", contract.RESULT_SCHEMA)):
            with self.subTest(schema=name):
                schema = SCHEMAS[name]
                Draft202012Validator.check_schema(schema)
                self.assertEqual(schema["properties"]["schema"]["const"], identifier)
                self.assertIs(schema["additionalProperties"], False)
        Draft202012Validator(SCHEMAS["request"]).validate(self.request)

    def test_result_vectors(self):
        for name, vector in VECTORS["results"].items():
            with self.subTest(name=name):
                result = result_for(self.request, **vector)
                Draft202012Validator(SCHEMAS["result"]).validate(result)
                self.assertEqual(contract.validate_result(result, request=self.request), result)

    def test_rejected_request_vectors(self):
        for vector in VECTORS["invalid_requests"]:
            with self.subTest(name=vector["name"]):
                request = copy.deepcopy(self.request)
                target = request
                for key in vector["path"][:-1]:
                    target = target[key]
                target[vector["path"][-1]] = vector["value"]
                with self.assertRaisesRegex(contract.ContractError, vector["expected_error"]):
                    contract.validate_request(request)

    def test_replay_vectors(self):
        for vector in VECTORS["replay_vectors"]:
            with self.subTest(name=vector["name"]):
                self.assertEqual(vector["request_id"], self.request["request_id"])
                self.assertEqual(contract.replay_disposition(vector["digest"], self.request),
                                 vector["expected"])

    def test_evidence_membership_vectors(self):
        vectors = VECTORS["evidence_membership"]
        payload = vectors["payload"]
        self.request["view"].update(payload=payload, digest=contract.view_digest(payload))
        for vector in vectors["vectors"]:
            with self.subTest(name=vector["name"]):
                result = result_for(self.request, evidence_refs=vector["evidence_refs"])
                if "expected_error" in vector:
                    with self.assertRaisesRegex(contract.ContractError, vector["expected_error"]):
                        contract.validate_result(result, request=self.request)
                else:
                    self.assertEqual(contract.validate_result(result, request=self.request), result)

    def test_open_shaped_view_without_evidence_targets(self):
        payload = {"graph": {"nodes": [{"id": "work-1"}]}, "nodes": {"id": "work-1"}}
        self.request["view"].update(payload=payload, digest=contract.view_digest(payload))
        result = result_for(self.request)
        self.assertEqual(contract.validate_result(result, request=self.request), result)
        result["evidence_refs"] = ["work-1"]
        with self.assertRaisesRegex(contract.ContractError, "scoped graph view"):
            contract.validate_result(result, request=self.request)

    def test_result_binds_request_and_view(self):
        for name in ("request_id", "request_digest", "view_digest"):
            with self.subTest(name=name):
                result = result_for(self.request)
                result[name] = "0" * 64
                with self.assertRaisesRegex(contract.ContractError, name):
                    contract.validate_result(result, request=self.request)

    def test_result_rejects_model_usage_and_overdue_elapsed_time(self):
        for name, value, error in (("model_calls", 1, "model calls"),
                                   ("cost_microusd", 1, "model spend"),
                                   ("elapsed_ms", 4001, "deadline")):
            with self.subTest(name=name):
                result = result_for(self.request)
                result["usage"][name] = value
                with self.assertRaisesRegex(contract.ContractError, error):
                    contract.validate_result(result, request=self.request)

    def test_output_limit_counts_utf8_bytes(self):
        result = result_for(self.request, answer="é" * 2048)
        self.assertEqual(contract.validate_result(result, request=self.request), result)
        result["answer"] += "x"
        with self.assertRaisesRegex(contract.ContractError, "max_output_bytes"):
            contract.validate_result(result, request=self.request)

    def test_request_freshness_bounds(self):
        self.assertEqual(contract.validate_request(self.request, now_ms=1400), self.request)
        with self.assertRaisesRegex(contract.ContractError, "stale at request validation"):
            contract.validate_request(self.request, now_ms=1401)
        self.request["deadline_ms"] = 1300
        with self.assertRaisesRegex(contract.ContractError, "deadline has expired"):
            contract.validate_request(self.request, now_ms=1300)
        self.request["freshness"]["snapshot_at_ms"] = 0
        with self.assertRaisesRegex(contract.ContractError, "stale when the request was created"):
            contract.validate_request(self.request)

    def test_integer_wire_model_and_digest(self):
        equivalent = self.request | {"created_at_ms": float(self.request["created_at_ms"])}
        schema = Draft202012Validator(SCHEMAS["request"])
        schema.validate(equivalent)
        self.assertEqual(contract.request_digest(equivalent), contract.request_digest(self.request))
        for field in ("created_at_ms", "deadline_ms"):
            bad = self.request | {field: 1 << 53}
            with self.subTest(field=field):
                errors = [(e.validator, list(e.path)) for e in schema.iter_errors(bad)]
                self.assertEqual(errors, [("maximum", [field])])
                with self.assertRaisesRegex(contract.ContractError, field):
                    contract.validate_request(bad)

    def test_request_semantic_rejections(self):
        for path, value, message in (
            (("view", "digest"), "0" * 64, "view digest does not match"),
            (("limits", "max_output_bytes"), 262145, "max_output_bytes exceeds"),
            (("limits", "max_cost_microusd"), 1, "forbids model spend"),
            (("task",), "retry\0", "task cannot contain NUL"),
            (("request_id",), "id\n", "request_id has invalid syntax"),
            (("freshness", "snapshot_at_ms"), self.request["created_at_ms"] + 1,
             "stale when the request was created"),
        ):
            request = copy.deepcopy(self.request)
            target = request if len(path) == 1 else request[path[0]]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaisesRegex(contract.ContractError, message):
                contract.validate_request(request)
        with self.assertRaisesRegex(contract.ContractError, "stored request digest"):
            contract.replay_disposition("not-a-digest", self.request)

    def test_denied_and_unavailable_dispositions_reject_an_answer(self):
        for status in ("denied", "unavailable"):
            with self.subTest(status=status), self.assertRaisesRegex(contract.ContractError, "cannot carry an answer"):
                contract.validate_result(result_for(self.request, status=status), request=self.request)

    def test_invalid_unicode_raises_contract_error(self):
        invalid = "\ud800"
        result = result_for(self.request, answer=invalid)
        with self.assertRaisesRegex(contract.ContractError, "answer.*UTF-8"):
            contract.validate_result(result, request=self.request)
        with self.assertRaisesRegex(contract.ContractError, "canonical JSON"):
            contract.view_digest({"nodes": [{"id": invalid}]})
        for field in ("task", "request_id"):
            with self.subTest(field=field):
                request = self.request | {field: invalid}
                with self.assertRaisesRegex(contract.ContractError, f"{field}.*UTF-8"):
                    contract.validate_request(request)
