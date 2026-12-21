# SPDX-License-Identifier: MIT
import hashlib
import json
import unittest

from ozma_sdk.delta_recipe import dependencies, validate


class DeltaRecipeTests(unittest.TestCase):
    def setUp(self):
        self.recipe = {
            'schema': 'org.ozma.delta-workflow/1',
            'run': 'run-1',
            'nodes': {
                'prepare': {'scope': 'deployment', 'parents': [], 'forward': 'apply', 'compensate': 'undo'},
                'publish': {
                    'scope': 'deployment',
                    'parents': ['prepare'],
                    'forward': 'publish',
                    'compensate': 'unpublish',
                },
            },
        }

    def test_digest_is_canonical_and_dependencies_are_preserved(self):
        canonical = json.dumps(
            self.recipe, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False
        )
        self.assertEqual(validate(self.recipe), hashlib.sha256(canonical.encode('utf-8')).hexdigest())
        self.assertEqual(dependencies(self.recipe), {'prepare': [], 'publish': ['prepare']})
        reordered = {
            'nodes': dict(reversed(list(self.recipe['nodes'].items()))),
            'run': 'run-1',
            'schema': self.recipe['schema'],
        }
        self.assertEqual(validate(reordered), validate(self.recipe))

    def test_rejects_shape_references_duplicates_and_cycles(self):
        mutations = []
        bad = dict(self.recipe)
        bad['extra'] = True
        mutations.append(bad)
        bad = json.loads(json.dumps(self.recipe))
        bad['nodes']['publish']['parents'] = ['unknown']
        mutations.append(bad)
        bad = json.loads(json.dumps(self.recipe))
        bad['nodes']['publish']['parents'] = ['prepare', 'prepare']
        mutations.append(bad)
        bad = json.loads(json.dumps(self.recipe))
        bad['nodes']['prepare']['parents'] = ['publish']
        mutations.append(bad)
        bad = json.loads(json.dumps(self.recipe))
        bad['nodes']['prepare']['forward'] = ''
        mutations.append(bad)
        for recipe in mutations:
            with self.subTest(recipe=recipe), self.assertRaises(ValueError):
                validate(recipe)


if __name__ == '__main__':
    unittest.main()
