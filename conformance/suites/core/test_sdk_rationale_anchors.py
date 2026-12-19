# SPDX-License-Identifier: MIT
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_rationale_anchors as rationale_anchors


HEADING = 'Enforcement observation and event identity'
PROSE_PATH = 'spec/prose/core/resource-lease.md'


def rationale_document():
    return {
        'format': rationale_anchors.FORMAT,
        'rationale': {
            'schema': 'org.ozma.sdk-rationale/1',
            'drafts': ['resource-lease-prose'],
            'records': [
                {'id': 'rationale.resource.observation', 'kind': 'principle', 'version': 1,
                 'rationale': 'Observation identity comes from its containing lease.',
                 'references': ['resource-lease-prose']},
                {'id': 'rationale.resource.event', 'kind': 'principle', 'version': 1,
                 'rationale': 'Events state their own lease and event identity.',
                 'references': ['resource-lease-prose']},
            ],
        },
        'draft_inventory': [{'id': 'resource-lease-prose', 'path': PROSE_PATH}],
        'mappings': [
            {'record_id': 'rationale.resource.observation', 'rule_id': 'resource.observation',
             'draft_id': 'resource-lease-prose'},
            {'record_id': 'rationale.resource.event', 'rule_id': 'resource.event',
             'draft_id': 'resource-lease-prose'},
        ],
    }


class SDKRationaleAnchors(unittest.TestCase):
    def test_checked_in_rationale_and_swapped_shared_section(self):
        result = rationale_anchors.validate(ROOT)
        self.assertEqual(result['missing_rationale'], [])
        self.assertEqual(result['unreferenced_drafts'], [])
        self.assertCountEqual([(m['record_id'], m['rule_id']) for m in result['mappings']], [
            ('rationale.resource.observation', 'resource.observation'),
            ('rationale.resource.event', 'resource.event'),
        ])
        data = json.loads((ROOT / 'spec/meta/rationale.json').read_text(encoding='utf-8'))
        first, second = data['mappings']
        first['rule_id'], second['rule_id'] = second['rule_id'], first['rule_id']
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'swapped.json'
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'reviewed rule pairs'):
                rationale_anchors.validate(ROOT, path)

    def _fixture(self, directory):
        root = Path(directory)
        metadata = root / 'spec/meta'
        metadata.mkdir(parents=True)
        prose = root / PROSE_PATH
        prose.parent.mkdir(parents=True)
        prose.write_text(f'## {HEADING}\n\nExplicit synthetic anchor prose.\n')
        (metadata / 'invariants.json').write_text(json.dumps({
            'version': 1,
            'rules': [
                {'id': rule, 'prose': PROSE_PATH}
                for rule in ('resource.observation', 'resource.event')
            ],
        }))
        content = prose.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        end_line = len(content.splitlines())
        anchors = [
            {'rule_id': rule, 'path': PROSE_PATH, 'heading': HEADING,
             'start_line': 1, 'end_line': end_line, 'sha256': digest}
            for rule in ('resource.observation', 'resource.event')
        ]
        (metadata / 'prose-anchors.json').write_text(json.dumps({
            'format': 'org.ozma.sdk-prose-anchors/1', 'anchors': anchors,
        }))
        rationale_path = metadata / 'rationale.json'
        rationale_path.write_text(json.dumps(rationale_document()))
        return root, prose, rationale_path

    def test_explicit_records_join_to_each_validated_anchor_and_draft_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root, _, _ = self._fixture(directory)
            result = rationale_anchors.validate(root)
            self.assertEqual(result['missing_rationale'], [])
            self.assertEqual(result['unreferenced_drafts'], [])
            self.assertEqual({(row['record_id'], row['rule_id'], row['path'])
                              for row in result['mappings']}, {
                ('rationale.resource.observation', 'resource.observation', PROSE_PATH),
                ('rationale.resource.event', 'resource.event', PROSE_PATH),
            })

    def test_missing_duplicate_and_dangling_mapping_rows_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root, _, path = self._fixture(directory)
            data = rationale_document()
            data['mappings'].pop()
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'incomplete rationale anchor mappings'):
                rationale_anchors.validate(root)

            data = rationale_document()
            data['mappings'].append(copy.deepcopy(data['mappings'][0]))
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'duplicate rationale mapping'):
                rationale_anchors.validate(root)

            data = rationale_document()
            data['mappings'][0]['record_id'] = 'rationale.missing'
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'dangling rationale record mapping'):
                rationale_anchors.validate(root)

            data = rationale_document()
            data['mappings'][0]['rule_id'] = 'resource.unknown'
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'dangling prose rule mapping'):
                rationale_anchors.validate(root)

    def test_draft_path_must_be_declared_referenced_and_match_anchor(self):
        with tempfile.TemporaryDirectory() as directory:
            root, _, path = self._fixture(directory)
            data = rationale_document()
            data['draft_inventory'][0]['path'] = 'spec/prose/core/other.md'
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'mapped draft path does not match'):
                rationale_anchors.validate(root)

            data = rationale_document()
            data['mappings'][0]['draft_id'] = 'draft.missing'
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'dangling draft mapping'):
                rationale_anchors.validate(root)

            data = rationale_document()
            data['rationale']['records'][0]['references'] = []
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'does not explicitly reference mapped draft'):
                rationale_anchors.validate(root)

    def test_stale_prose_anchor_digest_rejects_the_join(self):
        with tempfile.TemporaryDirectory() as directory:
            root, prose, _ = self._fixture(directory)
            prose.write_text(f'## {HEADING}\n\nChanged after indexing.\n')
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                rationale_anchors.validate(root)

    def test_duplicate_draft_inventory_ids_or_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root, _, path = self._fixture(directory)
            data = rationale_document()
            data['draft_inventory'].append(copy.deepcopy(data['draft_inventory'][0]))
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'duplicate draft inventory ID'):
                rationale_anchors.validate(root)
            data['draft_inventory'][1]['id'] = 'another-id'
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'duplicate draft inventory path'):
                rationale_anchors.validate(root)


if __name__ == '__main__':
    unittest.main()
