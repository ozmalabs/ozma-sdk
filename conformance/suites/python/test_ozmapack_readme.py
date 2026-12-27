# SPDX-License-Identifier: MIT
"""Run each self-contained OzmaPack example in the Python distribution guide."""

from pathlib import Path
import re
import unittest


class OzmaPackGuide(unittest.TestCase):
    def test_examples(self):
        path = Path(__file__).resolve().parents[3] / 'python' / 'README.md'
        guide = path.read_text(encoding='utf-8').split('## OzmaPack\n', 1)[1]
        section = re.split(r'^## ', guide, maxsplit=1, flags=re.M)[0]
        examples = re.findall(r'^```python\n(.*?)^```$', section, re.M | re.S)
        self.assertGreaterEqual(len(examples), 7)
        joint = []
        for i, code in enumerate(examples, 1):
            with self.subTest(example=i):
                namespace = {}
                exec(compile(code, f'{path}:example-{i}', 'exec'), namespace)
                if 'compare_verified_cache' in namespace:
                    joint.append(namespace['result'])

        self.assertEqual(len(joint), 1)
        report = joint[0]
        self.assertEqual((report.outcome, report.authority), ('complete', 'none'))
        self.assertEqual([r.excluded_by for r in report.rows], [
            ('warm_calls', 'staging', 'final'), ('warm_calls',),
            ('warm_calls', 'staging', 'final'), (),
        ])
        self.assertEqual(report.frontier, (report.rows[3],))
        row = report.frontier[0]
        self.assertEqual((row.staging, row.final), (4102, 12297))
        self.assertEqual(row.batch.measurement.layouts, ('paged',))
        self.assertEqual((row.batch.measurement.costs.warm_calls, row.batch.measurement.costs.peak),
                         (0, 4099))
