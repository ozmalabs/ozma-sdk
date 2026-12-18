# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_graph as graph


class SDKGraph(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshot = graph.build()

    def test_offline_determinism_and_impact(self):
        self.assertEqual(self.snapshot, graph.build())
        impacted = graph.impact(self.snapshot, 'org.ozma.service-contract/1')
        self.assertIn('invariant:interface.application', impacted)
        view = graph.explain(self.snapshot, 'org.ozma.interface-intent/1')
        self.assertIn('invariant:interface.application', view['invariants'])
        self.assertTrue(any(e['kind'] == 'check_source' for e in view['relationships']))
        self.assertIn('ozagia-console-web/draft-1', impacted)
        self.assertNotIn('invariant:resource.lease', impacted)
        self.assertIn('spec/schemas/core/crypto-policy-v1.schema.json', graph.impact(
            self.snapshot, 'https://ozma.dev/schemas/core/crypto-suite-v1.schema.json'))
        self.assertEqual(self.snapshot['nodes']['org.ozma.display/1']['kind'], 'marker')
        with self.assertRaisesRegex(ValueError, 'unknown node'):
            graph.impact(self.snapshot, 'display')

    def test_observation_and_event_are_not_interchangeable(self):
        schema = json.loads((ROOT / 'spec/schemas/core/resource-lease-v1.schema.json').read_text(),
                            object_pairs_hook=graph.unique)
        observation = dict(resource='memoryBytes', strength='hard', source='fixture', observedAtMs=1)
        event = dict(observation, kind='enforcement', leaseId='lease-A')
        for path, valid, invalid in [('$defs/lease/properties/enforcement/items', observation, event),
                                     ('properties/events/items', event, observation)]:
            validator = Draft202012Validator({'$defs': schema['$defs'], **graph.pointer(schema, '/' + path)})
            validator.validate(valid)
            self.assertFalse(validator.is_valid(invalid))

    def test_reject_structural_drift(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in self.snapshot['sources']:
                (root / name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(ROOT / name, root / name)
            lease = root / 'spec/schemas/core/resource-lease-v1.schema.json'
            original = lease.read_text()
            for before, after, reason in [
                ('"$defs":', '"$defs": {}, "$defs":', 'duplicate JSON key'),
                ('#/$defs/positive', '#/$defs/absent', 'unresolved pointer'),
                ('#/$defs/positive', 'https://invalid.example/schema', 'unknown schema ref'),
                ('"fencingToken",', '', 'required fields changed'),
                ('"#/$defs/lease"', '"#/$defs/claim"', 'record binding changed'),
                ('"leaseEpoch": {"$ref": "#/$defs/positive"}',
                 '"leaseEpoch": {"$ref": "#/$defs/time"}', 'leaseEpoch'),
            ]:
                with self.subTest(reason=reason):
                    self.assertIn(before, original)
                    lease.write_text(original.replace(before, after))
                    with self.assertRaisesRegex(ValueError, reason):
                        graph.build(root)
            lease.write_text(original)
            (root / 'spec/schemas/stray.schema.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'unregistered schema'):
                graph.build(root)

    def test_pointer_and_literal_boundaries(self):
        self.assertEqual(graph.pointer({'a/b': [{'~': 1}]}, '/a~1b/0/~0'), 1)
        self.assertEqual(list(graph.references({'const': {'$ref': 'data'}})), [])
        with self.assertRaisesRegex(ValueError, 'unsupported reference scope'):
            list(graph.references({'properties': {'a': {'$id': 'sub'}}}))
