# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'python'))
from ozma_sdk import ozmads_code_graph as graph


class CodeGraph(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((ROOT / 'conformance/golden/code-graph-draft-1.json').read_bytes())

    def test_projection_and_revision(self):
        tree = graph.current(self.doc)
        self.assertEqual(graph.create(tree, authority='graph'), self.doc)
        new = copy.deepcopy(tree)
        new['nodes']['a']['data'] = '/w=='
        updated = graph.append(self.doc, new, 'edit')
        self.assertEqual(graph.read_projection(updated, self.doc['head']), b'//x\r\n')
        self.assertEqual(graph.project(graph.current(updated)), b'//x\xff')
        with self.assertRaises(ValueError):
            graph.read_projection(updated, '0' * 64)
        with self.assertRaises(ValueError):
            graph.current(updated, self.doc['head'])

    def test_invalid_ownership_and_noncanonical_data(self):
        for children in [['a', 'a'], ['b'], ['r'], ['missing']]:
            tree = copy.deepcopy(graph.current(self.doc))
            tree['nodes']['r']['children'] = children
            with self.assertRaises(ValueError):
                graph.project(tree)
        tree = graph.current(self.doc)
        tree['nodes']['a']['data'] = '/x=='
        with self.assertRaises(ValueError):
            graph.project(tree)

    def test_reject_corrupt_history_and_unknown_schema(self):
        with self.assertRaises(ValueError):
            graph.current({**self.doc, 'schema':'unknown'})
        self.doc['history'][self.doc['head']]['action'] = 'other'
        with self.assertRaises(ValueError):
            graph.current(self.doc)
