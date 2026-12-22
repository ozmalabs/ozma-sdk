import json
import unittest
from pathlib import Path

from ozma_sdk.graph_workload import GraphWorkloadError, validate, validate_json

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = dict(source="ozagia", apertureId="mesh-a/studio", scope="mesh-a",
                generation=7, revision=12)
VISIBLE = {"node-a", "node-b"}
CAPS = {"workload-counts/v1"}


class GraphWorkloadTest(unittest.TestCase):
    def setUp(self):
        self.good = json.loads((ROOT / "golden/graph-workload-v1-positive.json").read_text())

    def test_positive_shared_vector(self):
        self.assertIs(validate(self.good, EXPECTED, VISIBLE, CAPS), self.good)

    def test_candidate_matches_reference_limits(self):
        schema = json.loads((ROOT / 'candidates/graph-workload-v1.schema.json').read_text())
        registered = json.loads((ROOT.parent / 'spec/schemas/core/graph-workload-v1.schema.json').read_text())
        self.assertEqual(registered['properties'], schema['properties'])
        self.assertEqual(registered['x-ozma-wire-discriminator'], self.good['schema'])
        self.assertEqual(set(schema['required']), set(self.good))
        self.assertEqual(schema['properties']['records']['maxItems'], 4096)
        self.assertEqual(schema['properties']['schema']['const'], self.good['schema'])
        self.good['records'][0]['id'] = 'worker:abcdef'
        validate(self.good, EXPECTED, {'worker:abcdef', 'node-b'}, CAPS)

    def test_negative_shared_vectors(self):
        vectors = json.loads((ROOT / "golden/graph-workload-v1-negative.json").read_text())
        for vector in vectors:
            with self.subTest(vector["case"]):
                with self.assertRaises(GraphWorkloadError):
                    validate(vector["envelope"], EXPECTED, VISIBLE, CAPS)

    def test_json_duplicate_keys_rejected(self):
        raw = '{"schema":"bad","schema":"ozma.graph-workload/v1"}'
        with self.assertRaises(GraphWorkloadError):
            validate_json(raw, EXPECTED, VISIBLE, CAPS)

    def test_identity_and_capability_are_out_of_band(self):
        with self.assertRaises(GraphWorkloadError):
            validate(self.good, {**EXPECTED, "revision": 13}, VISIBLE, CAPS)
        with self.assertRaises(GraphWorkloadError):
            validate(self.good, EXPECTED, VISIBLE, set())

    def test_non_integer_boolean_rejected(self):
        bad = json.loads(json.dumps(self.good))
        bad["records"][0]["running"] = True
        with self.assertRaises(GraphWorkloadError):
            validate(bad, EXPECTED, VISIBLE, CAPS)


if __name__ == "__main__":
    unittest.main()
