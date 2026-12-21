# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_anchors import Anchor, Resource


class DeltaAnchors(unittest.TestCase):
    def setUp(self):
        self.resource = Resource('authority', 'domain', 'key')

    def test_deterministic_ids_and_capture_resolve(self):
        resource = Resource('authority', 'domain', 'key')
        self.assertEqual(resource.id, self.resource.id)
        self.assertNotEqual(resource.id, Resource('authority', 'domain', 'other').id)
        state = {'resource_id': self.resource.id, 'revision': 0, 'text': 'hello', 'changes': []}
        anchor = Anchor.capture(self.resource, state, 1, 4)
        self.assertEqual(anchor.before, 'ell')
        self.assertEqual(anchor.resolve(state), (1, 4))
        self.assertEqual(anchor.id, Anchor.capture(self.resource, state, 1, 4).id)

    def test_rebase_after_disjoint_insert(self):
        state = {
            'resource_id': self.resource.id,
            'revision': 1,
            'text': 'Xhello',
            'changes': [{'applied_revision': 1, 'start': 0, 'end': 0, 'before': '', 'after': 'X'}],
        }
        anchor = Anchor(self.resource, 0, 1, 4, 'ell')
        self.assertEqual(anchor.resolve(state), (2, 5))

    def test_reject_resource_mismatch_stale_target_and_overlap(self):
        anchor = Anchor(self.resource, 0, 1, 3, 'el')
        state = {'resource_id': 'wrong', 'revision': 0, 'text': 'hello', 'changes': []}
        with self.assertRaises(ValueError):
            anchor.resolve(state)
        state['resource_id'] = self.resource.id
        state['revision'] = 1
        state['text'] = 'hXlo'
        state['changes'] = [{'applied_revision': 1, 'start': 1, 'end': 2, 'before': 'e', 'after': 'X'}]
        with self.assertRaises(ValueError):
            anchor.resolve(state)


if __name__ == '__main__':
    unittest.main()
