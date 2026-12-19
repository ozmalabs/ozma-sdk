# SPDX-License-Identifier: MIT
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_snapshot_diff as snapshot_diff


def snapshot(*, invariant=True, meaning='obligation A', explained='prose/a.md', consumer=True):
    nodes = {
        'subject': {'kind': 'declaration', 'status': 'draft'},
        'prose/a.md': {'kind': 'prose'},
        'consumer': {'kind': 'check'},
    }
    if explained not in nodes:
        nodes[explained] = {'kind': 'prose'}
    edges = []
    if invariant:
        nodes['invariant:rule.a'] = {'kind': 'invariant', 'meaning': meaning, 'fields': ['a']}
        edges.extend([
            {'source': 'invariant:rule.a', 'kind': 'constrains', 'target': 'subject', 'detail': '/a'},
            {'source': 'invariant:rule.a', 'kind': 'explained_by', 'target': explained, 'detail': ''},
        ])
        if consumer:
            edges.append({'source': 'consumer', 'kind': 'check_source',
                          'target': 'invariant:rule.a', 'detail': 'rule.a'})
    return {
        'version': 1,
        'sources': {'spec/example.json': 'a' * 64},
        'nodes': nodes,
        'edges': edges,
    }


class SDKSnapshotDiff(unittest.TestCase):
    def test_removed_node_retains_old_node_and_incoming_consumer_edges(self):
        old = snapshot()
        new = snapshot(invariant=False)
        before = copy.deepcopy(old), copy.deepcopy(new)
        result = snapshot_diff.diff_snapshots(old, new)
        removed, = result['nodes']['removed']
        self.assertEqual(removed['id'], 'invariant:rule.a')
        self.assertEqual(removed['node'], old['nodes']['invariant:rule.a'])
        self.assertEqual(removed['incoming_edges'], [
            {'source': 'consumer', 'kind': 'check_source',
             'target': 'invariant:rule.a', 'detail': 'rule.a'},
        ])
        self.assertEqual(result['compatibility'], 'not assessed')
        self.assertTrue(result['review_required'])
        self.assertEqual((old, new), before)

    def test_reverse_diff_reports_removed_objects_as_additions(self):
        old = snapshot()
        new = snapshot(invariant=False)
        forward = snapshot_diff.diff_snapshots(old, new)
        reverse = snapshot_diff.diff_snapshots(new, old)
        self.assertEqual(reverse['nodes']['added'], [
            {'id': 'invariant:rule.a', 'node': old['nodes']['invariant:rule.a']},
        ])
        self.assertEqual(reverse['edges']['added'], forward['edges']['removed'])
        self.assertEqual(reverse['nodes']['removed'], [])

    def test_changed_invariant_node_or_obligation_edges_require_review(self):
        changed_node = snapshot(meaning='obligation B')
        node_result = snapshot_diff.diff_snapshots(snapshot(), changed_node)
        self.assertTrue(node_result['review_required'])
        self.assertEqual(node_result['invariant_review'][0]['change'], 'changed')
        self.assertEqual(node_result['invariant_review'][0]['old']['meaning'], 'obligation A')
        self.assertEqual(node_result['invariant_review'][0]['new']['meaning'], 'obligation B')

        changed_edge = snapshot(explained='prose/b.md')
        edge_result = snapshot_diff.diff_snapshots(snapshot(), changed_edge)
        self.assertTrue(edge_result['review_required'])
        review = edge_result['invariant_review'][0]
        self.assertEqual(review['invariant'], 'invariant:rule.a')
        self.assertIn({'source': 'invariant:rule.a', 'kind': 'explained_by',
                       'target': 'prose/a.md', 'detail': ''}, review['old_edges'])
        self.assertIn({'source': 'invariant:rule.a', 'kind': 'explained_by',
                       'target': 'prose/b.md', 'detail': ''}, review['new_edges'])

    def test_added_invariant_is_flagged_for_review(self):
        result = snapshot_diff.diff_snapshots(snapshot(invariant=False), snapshot())
        self.assertTrue(result['review_required'])
        self.assertEqual(result['invariant_review'][0]['change'], 'added')

    def test_source_digest_changes_are_directional_and_deterministic(self):
        old, new = snapshot(), snapshot()
        new['sources']['spec/example.json'] = 'b' * 64
        forward = snapshot_diff.diff_snapshots(old, new)
        self.assertTrue(forward['review_required'])
        self.assertEqual(forward['sources']['changed'], [
            {'path': 'spec/example.json', 'old': 'a' * 64, 'new': 'b' * 64},
        ])
        reverse = snapshot_diff.diff_snapshots(new, old)
        self.assertEqual(reverse['sources']['changed'][0]['old'], 'b' * 64)
        self.assertEqual(reverse['sources']['changed'][0]['new'], 'a' * 64)
        self.assertEqual(json.dumps(forward, sort_keys=True),
                         json.dumps(snapshot_diff.diff_snapshots(old, new), sort_keys=True))

    def test_raw_identity_separate_from_structural_change(self):
        a = json.dumps(snapshot(), indent=2)
        b = a.replace('\n', '\r\n')
        result = snapshot_diff.diff_json(a, b)
        self.assertFalse(result['review_required'])
        self.assertEqual(result['input_utf8_sha256'], {
            'old': hashlib.sha256(a.encode()).hexdigest(), 'new': hashlib.sha256(b.encode()).hexdigest()})
        changed = snapshot()
        del changed['nodes']['consumer']
        changed['edges'].pop()
        self.assertTrue(snapshot_diff.diff_snapshots(snapshot(consumer=False), changed)['review_required'])

    def test_json_input_rejects_duplicate_keys_at_any_depth(self):
        duplicate_top = '{"version":1,"version":1,"sources":{},"nodes":{},"edges":[]}'
        duplicate_nested = ('{"version":1,"sources":{},"nodes":{"n":{"kind":"document",'
                            '"kind":"check"}},"edges":[]}')
        for text in (duplicate_top, duplicate_nested):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
                snapshot_diff.parse_snapshot(text)

    def test_both_supplied_snapshots_must_pass_graph_v1_validation(self):
        valid = snapshot()
        malformed = copy.deepcopy(valid)
        malformed['version'] = True
        with self.assertRaisesRegex(ValueError, 'version must be integer 1'):
            snapshot_diff.diff_snapshots(valid, malformed)

        malformed = copy.deepcopy(valid)
        malformed['edges'][0]['target'] = 'missing-node'
        with self.assertRaisesRegex(ValueError, 'dangling edge'):
            snapshot_diff.diff_snapshots(valid, malformed)

        with self.assertRaisesRegex(ValueError, 'invalid old snapshot JSON'):
            snapshot_diff.diff_json('{', json.dumps(valid))

    def test_excessive_json_depth_is_a_validation_error(self):
        with self.assertRaises(ValueError):
            snapshot_diff.parse_snapshot('[' * 25000 + ']' * 25000)


if __name__ == '__main__':
    unittest.main()
