# SPDX-License-Identifier: MIT
import copy
import hashlib
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_graph
import sdk_rationale_report as report


class SDKRationaleReport(unittest.TestCase):
    def test_actual_checkout_report_exposes_explicit_records_anchors_and_unmapped_rules(self):
        result = report.build_report(ROOT)
        self.assertEqual(result['format'], report.FORMAT)
        self.assertEqual(result['graph_version'], 1)
        self.assertEqual(result['missing_rationale'], [])
        self.assertEqual(result['orphan_declared_drafts'], [])
        self.assertEqual({row['rule_id'] for row in result['records']}, {
            'resource.observation', 'resource.event',
        })
        self.assertEqual({row['rule_id']: row['kind'] for row in result['records']}, {
            'resource.observation': 'principle', 'resource.event': 'decision',
        })
        self.assertEqual({row['version'] for row in result['records']}, {1})
        for row in result['records']:
            self.assertTrue(row['rationale'].strip())
            self.assertEqual(row['supersedes'], [])
            self.assertEqual(row['draft_path'], 'spec/prose/core/resource-lease.md')
            self.assertEqual(row['anchor']['start_line'], 127)
            self.assertEqual(row['anchor']['end_line'], 137)
            self.assertRegex(row['anchor']['sha256'], r'^[0-9a-f]{64}$')

        graph = sdk_graph.build(ROOT)
        expected_unmapped = sorted(
            key for key, node in graph['nodes'].items()
            if node['kind'] == 'invariant' and key not in {
                'invariant:resource.observation', 'invariant:resource.event',
            }
        )
        self.assertEqual(result['unmapped_invariants'], expected_unmapped)

    def test_reports_explicit_history_missing_text_and_orphan_independently(self):
        path = ROOT / 'spec/meta/rationale.json'
        data = json.loads(path.read_bytes())
        principle, decision = data['rationale']['records']
        del principle['rationale']
        decision['supersedes'] = [principle['id']]
        data['rationale']['drafts'].append('extra')
        data['draft_inventory'].append({'id': 'extra', 'path': 'spec/prose/core/reference.md'})
        with tempfile.TemporaryDirectory() as tmp:
            replacement = Path(tmp) / 'rationale.json'
            replacement.write_text(json.dumps(data))
            original = Path.open

            def substitute(source, *args, **kwargs):
                return original(replacement if source == path else source, *args, **kwargs)

            with mock.patch.object(Path, 'open', substitute):
                result = report.build_report(ROOT)
        self.assertEqual(result['missing_rationale'], [principle['id']])
        self.assertEqual(result['orphan_declared_drafts'], ['extra'])
        event = next(row for row in result['records'] if row['id'] == decision['id'])
        self.assertEqual(event['supersedes'], [principle['id']])

    def test_rejects_missing_or_retargeted_explained_by_edges(self):
        original = sdk_graph.build

        def missing_edge(root):
            graph = copy.deepcopy(original(root))
            graph['edges'] = [edge for edge in graph['edges'] if not (
                edge['source'] == 'invariant:resource.observation' and edge['kind'] == 'explained_by'
            )]
            return graph

        with mock.patch.object(report.sdk_graph, 'build', side_effect=missing_edge):
            with self.assertRaisesRegex(ValueError, 'inconsistent explained_by edge'):
                report.build_report(ROOT)

        def wrong_target(root):
            graph = copy.deepcopy(original(root))
            edge = next(edge for edge in graph['edges'] if
                        edge['source'] == 'invariant:resource.event' and edge['kind'] == 'explained_by')
            edge['target'] = 'spec/prose/core/other.md'
            return graph

        with mock.patch.object(report.sdk_graph, 'build', side_effect=wrong_target):
            with self.assertRaisesRegex(ValueError, 'inconsistent explained_by edge'):
                report.build_report(ROOT)

    def test_rejects_graph_source_digest_drift(self):
        original = sdk_graph.build

        def changed_digest(root):
            graph = copy.deepcopy(original(root))
            graph['sources']['spec/meta/invariants.json'] = '0' * 64
            return graph

        with mock.patch.object(report.sdk_graph, 'build', side_effect=changed_digest):
            with self.assertRaisesRegex(ValueError, 'graph source changed during report assembly'):
                report.build_report(ROOT)

    def test_rejects_rationale_input_changed_during_report_assembly(self):
        original = report._digest
        calls = 0
        rationale_path = ROOT / 'spec/meta/rationale.json'

        def drift(path):
            nonlocal calls
            path = Path(path)
            if path == rationale_path:
                calls += 1
                digest = original(path)
                return digest if calls == 1 else hashlib.sha256(b'changed rationale').hexdigest()
            return original(path)

        with mock.patch.object(report, '_digest', side_effect=drift):
            with self.assertRaisesRegex(ValueError, 'rationale report input changed'):
                report.build_report(ROOT)

    def test_rejects_anchor_index_drift(self):
        original = report._digest
        values = iter(['0' * 64, '1' * 64])

        def drift(path):
            return next(values) if path.name == 'prose-anchors.json' else original(path)

        with mock.patch.object(report, '_digest', side_effect=drift):
            with self.assertRaisesRegex(ValueError, 'rationale report input changed'):
                report.build_report(ROOT)

    def test_cli_json_is_deterministic(self):
        outputs = []
        for _ in range(2):
            stream = io.StringIO()
            with redirect_stdout(stream):
                status = report.main(['--root', str(ROOT)])
            self.assertEqual(status, 0)
            outputs.append(stream.getvalue())
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(json.loads(outputs[0])['format'], report.FORMAT)


if __name__ == '__main__':
    unittest.main()
