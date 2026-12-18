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
import sdk_prose_anchors as anchors


class SDKProseAnchors(unittest.TestCase):
    def _fixture(self, directory, prose):
        root = Path(directory)
        (root / 'spec/meta').mkdir(parents=True)
        prose_path = root / 'spec/prose/core/resource-lease.md'
        prose_path.parent.mkdir(parents=True)
        prose_path.write_text(prose)
        rules = [
            {'id': rule_id, 'prose': 'spec/prose/core/resource-lease.md'}
            for rule_id in ('resource.observation', 'resource.event')
        ]
        (root / 'spec/meta/invariants.json').write_text(json.dumps({'version': 1, 'rules': rules}))
        start = 1
        end = len(prose_path.read_bytes().splitlines(keepends=True))
        digest = hashlib.sha256(prose_path.read_bytes()).hexdigest()
        anchor_rows = [
            {'rule_id': rule_id, 'path': 'spec/prose/core/resource-lease.md',
             'heading': 'Enforcement observation and event identity',
             'start_line': start, 'end_line': end, 'sha256': digest}
            for rule_id in ('resource.observation', 'resource.event')
        ]
        index_path = root / 'spec/meta/prose-anchors.json'
        index_path.write_text(json.dumps({'format': anchors.FORMAT, 'anchors': anchor_rows}))
        return root, index_path, prose_path, anchor_rows

    def test_checked_in_resource_observation_and_event_anchors_validate(self):
        result = anchors.validate(ROOT)
        self.assertEqual({row['rule_id'] for row in result['anchors']}, {
            'resource.observation', 'resource.event',
        })
        self.assertEqual({(row['path'], row['heading'], row['start_line'], row['end_line'])
                          for row in result['anchors']}, {
            ('spec/prose/core/resource-lease.md',
             'Enforcement observation and event identity', 127, 137),
        })

    def test_ledger_identity_is_unambiguous(self):
        with tempfile.TemporaryDirectory() as directory:
            root, _, _, _ = self._fixture(
                directory, '## Enforcement observation and event identity\n\nText.\n')
            path = root / 'spec/meta/invariants.json'
            ledger = json.loads(path.read_text())
            for version in (True, 1.0, 2):
                path.write_text(json.dumps(dict(ledger, version=version)))
                with self.assertRaisesRegex(ValueError, 'invalid invariant ledger'):
                    anchors.validate(root)
            ledger['rules'].insert(0, {'id': 'resource.event', 'prose': 'other.md'})
            path.write_text(json.dumps(ledger))
            with self.assertRaisesRegex(ValueError, 'duplicate ledger rule'):
                anchors.validate(root)

    def test_missing_and_duplicate_anchor_records_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root, index_path, _, rows = self._fixture(
                directory, '## Enforcement observation and event identity\n\nText.\n')
            index_path.write_text(json.dumps({'format': anchors.FORMAT, 'anchors': rows[:1]}))
            with self.assertRaisesRegex(ValueError, 'missing prose anchor rules'):
                anchors.validate(root)

            index_path.write_text(json.dumps({'format': anchors.FORMAT,
                                              'anchors': [rows[0], rows[0]]}))
            with self.assertRaisesRegex(ValueError, 'duplicate prose anchor rule'):
                anchors.validate(root)

    def test_fenced_heading_is_not_an_anchor_and_duplicate_real_heading_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root, _, _, _ = self._fixture(
                directory, '```md\n## Enforcement observation and event identity\n```\n')
            with self.assertRaisesRegex(ValueError, 'missing prose heading'):
                anchors.validate(root)

        with tempfile.TemporaryDirectory() as directory:
            root, _, _, _ = self._fixture(
                directory, '## Enforcement observation and event identity\n\nOne.\n'
                '## Enforcement observation and event identity\n\nTwo.\n')
            with self.assertRaisesRegex(ValueError, 'duplicate prose heading'):
                anchors.validate(root)

    def test_empty_section_and_changed_range_or_digest_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root, index_path, prose_path, rows = self._fixture(
                directory, '## Enforcement observation and event identity\n\n## Following\n')
            empty_rows = copy.deepcopy(rows)
            for row in empty_rows:
                row['end_line'] = 2
            index_path.write_text(json.dumps({'format': anchors.FORMAT, 'anchors': empty_rows}))
            with self.assertRaisesRegex(ValueError, 'empty prose section'):
                anchors.validate(root)

            changed_range = copy.deepcopy(rows)
            for row in changed_range:
                row['end_line'] += 1
            index_path.write_text(json.dumps({'format': anchors.FORMAT, 'anchors': changed_range}))
            with self.assertRaisesRegex(ValueError, 'line range changed'):
                anchors.validate(root)

        with tempfile.TemporaryDirectory() as directory:
            root, index_path, prose_path, rows = self._fixture(
                directory, '## Enforcement observation and event identity\n\nText.\n')
            prose_path.write_text('## Enforcement observation and event identity\n\nChanged.\n')
            index_path.write_text(json.dumps({'format': anchors.FORMAT, 'anchors': rows}))
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                anchors.validate(root)


if __name__ == '__main__':
    unittest.main()
