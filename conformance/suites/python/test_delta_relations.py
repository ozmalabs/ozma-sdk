# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_relations import anchor, resolve, validate_relation


class DeltaRelations(unittest.TestCase):
    def test_anchor_resolves_only_stable_id_and_unchanged_path_value(self):
        original = {'id': 'r1', 'point': 'p1', 'value': {'nested': {'name': 'same'}}}
        saved = anchor(original, ['nested', 'name'])
        self.assertEqual(saved, {'id': 'r1', 'point': 'p1', 'path': ['nested', 'name'], 'before': 'same'})
        updated = {'id': 'r1', 'point': 'p2', 'value': {'nested': {'name': 'same', 'extra': 1}}}
        self.assertEqual(
            resolve(updated, saved), {'id': 'r1', 'point': 'p2', 'path': ['nested', 'name'], 'before': 'same'}
        )
        for changed in (
            {'id': 'other', 'point': 'p2', 'value': updated['value']},
            {'id': 'r1', 'point': 'p2', 'value': {'nested': {'name': 'changed'}}},
            {'id': 'r1', 'point': 'p2', 'value': {}},
        ):
            with self.assertRaises(ValueError):
                resolve(changed, saved)

    def test_path_requires_string_keys_and_existing_object_path(self):
        record = {'id': 'r', 'point': 'p', 'value': {'a': 1}}
        for path in (['missing'], [0], 'a'):
            with self.assertRaises(ValueError):
                anchor(record, path)

    def test_relation_exact_shape_and_kind(self):
        endpoint = anchor({'id': 'r', 'point': 'p', 'value': {'a': True}}, ['a'])
        relation = {'source': endpoint, 'target': endpoint, 'kind': 'requires'}
        self.assertIs(validate_relation(relation), relation)
        for bad in (
            {**relation, 'extra': 1},
            {**relation, 'kind': 'unknown'},
            {**relation, 'target': {**endpoint, 'extra': 1}},
        ):
            with self.assertRaises(ValueError):
                validate_relation(bad)


if __name__ == '__main__':
    unittest.main()
