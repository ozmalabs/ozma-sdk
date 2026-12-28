# SPDX-License-Identifier: MIT
"""Run each self-contained OzmaPack example in the Python distribution guide."""

from dataclasses import replace
from pathlib import Path
import re
import unittest


class OzmaPackGuide(unittest.TestCase):
    def test_examples(self):
        path = Path(__file__).resolve().parents[3] / 'python' / 'README.md'
        guide = path.read_text(encoding='utf-8').split('## OzmaPack\n', 1)[1]
        section = re.split(r'^## ', guide, maxsplit=1, flags=re.M)[0]
        examples = re.findall(r'^```python\n(.*?)^```$', section, re.M | re.S)
        self.assertGreaterEqual(len(examples), 19)
        ranges = []
        growth = []
        joint = []
        recovery = []
        tiers = []
        switches = []
        inspections = []
        admissions = []
        comparisons = []
        file_limits = []
        repacks = []
        traced = []
        for i, code in enumerate(examples, 1):
            with self.subTest(example=i):
                namespace = {}
                exec(compile(code, f'{path}:example-{i}', 'exec'), namespace)
                if 'read_attempt_range' in namespace:
                    ranges.append(tuple(namespace[k] for k in ('exact', 'failures', 'failed', 'incomplete')))
                if 'published' in namespace and 'measure_file_growth' in namespace:
                    growth.append((namespace['published'], namespace['fresh'], namespace['later']))
                if 'compare_verified_cache' in namespace:
                    ctx, option, view = namespace['grants'][namespace['tag']('admit'), 'paged']
                    confirm = namespace['confirm_file']
                    evidence = namespace['trusted']
                    self.assertIs(confirm(ctx, option, view, (3,), evidence['paged']), True)
                    self.assertIs(confirm(ctx, option, view, (3,), evidence['stream']), False)
                    joint.append(tuple(namespace[k] for k in (
                        'result', 'edited', 'tighter', 'fits', 'short', 'paged_length')))
                if 'account_recovery' in namespace:
                    recovery.append((namespace['first'], namespace['later']))
                if 'assess_tiers' in namespace:
                    tiers.append(namespace)
                if 'compare_switches' in namespace:
                    switches.append((namespace['both'], namespace['limited']))
                if 'inspect_pair' in namespace:
                    inspections.append(namespace['shapes'])
                if 'estimate_sparse_rebuild' in namespace:
                    admissions.append(tuple(namespace[k] for k in ('short_slots', 'short_bytes', 'plans', 'tail')))
                if 'append_pair' in namespace:
                    comparisons.append((namespace['refusals'], namespace['plans']))
                if 'replace_value' in namespace:
                    file_limits.append(namespace)
                if 'convert_snapshot' in namespace:
                    repacks.append(namespace)
                if 'publish_traced_edit' in namespace:
                    traced.append(namespace)

        self.assertEqual(len(traced), 1)
        demo = traced[0]
        count, size = demo['by_count'], demo['by_bytes']
        self.assertEqual(len({r.provenance for r in demo['receipts']}), 2)
        for result in (count, size):
            self.assertEqual((result.outcome, result.authority), ('complete', 'none'))
            self.assertEqual([r.layout for r in result.rows], ['stream', 'paged'])
        self.assertEqual((count.rows[0].completed, size.rows[1].completed), (2, 2))
        self.assertEqual([(r.completed, r.first_refusal, r.emission, r.limit)
                          for r in (count.rows[1], size.rows[0])],
                         [(0, 1, 2, 'max_new_blocks'), (0, 1, 1, 'max_new_bytes')])

        self.assertEqual(len(repacks), 1)
        repack = repacks[0]
        size, cap = repack['snapshot_size'], repack['retry_cap']
        self.assertLessEqual(size, repack['snapshot_cap'])
        self.assertEqual(repack['approvals'], [size, size, cap, cap])
        self.assertLess(repack['snapshot_cap'], repack['final_size'])
        self.assertLessEqual(repack['final_size'], cap)
        self.assertEqual(repack['simultaneous'], len(repack['original']) + repack['final_size'])
        result = repack['result']
        self.assertTrue(result.committed)
        self.assertEqual(result.pins[0].generation, result.head)
        self.assertNotEqual(result.pins[0].revision, repack['pin'].revision)

        self.assertEqual(len(file_limits), 1)
        capped = file_limits[0]
        self.assertLess(capped['before'], capped['after_refusal'])
        self.assertLess(capped['after_refusal'], capped['measured'])
        self.assertEqual(capped['reopened'], capped['head'])
        self.assertNotEqual(capped['retried'], capped['head'])
        self.assertEqual(capped['retried'], capped['expected'])
        self.assertEqual(capped['final_size'], capped['measured'])

        self.assertEqual(len(comparisons), 1)
        refusals, pair = comparisons[0]
        self.assertEqual(refusals, ['new block count limit', 'new block byte limit',
                                    'comparison count limit', 'comparison byte limit'])
        self.assertEqual([(p.pin.resource, p.preflight_slots, p.writer_edges, p.writer_leaf_reads,
                           p.writer_leaf_bytes) for p in pair], [('new', 0, 0, 1, 2), ('reuse', 0, 0, 1, 2)])

        self.assertEqual(len(tiers), 1)
        example, = tiers
        report, selection = example['tiers'], example['selection']
        self.assertEqual((report.outcome, report.authority), ('complete', 'none'))
        healthy, lost = report.cases
        self.assertEqual((healthy.losses, healthy.history, healthy.pins, healthy.gaps),
                         ((), 'supported', ('supported', 'supported'), ()))
        self.assertEqual((lost.losses, lost.named_owners, lost.depth_owners), (('east',), (0,), ()))
        self.assertEqual((lost.history, lost.pins, lost.gaps),
                         ('unavailable', ('unavailable', 'supported'), ((example['keys'][0], 'unavailable'),)))
        confirm = example['confirm']
        old, new = selection.payload
        east, west = old.copies
        changed = replace(old, copies=(east, replace(west, state='supported')))
        for stage in ('start', 'release'):
            self.assertIs(confirm(stage, selection, 12), True)
            self.assertIs(confirm(stage, replace(selection, payload=(changed, new)), 12), False)
            self.assertIs(confirm(stage, replace(selection, epoch='other'), 12), False)
            self.assertIs(confirm(stage, selection, 13), False)

        self.assertEqual(len(admissions), 1)
        short_slots, short_bytes, plans, tail = admissions[0]
        self.assertIsNone(short_slots)
        self.assertIsNone(short_bytes)
        self.assertEqual([(p.layout, p.source.edges, p.revalidation_edges, p.rebuild_edges, p.writer_leaf_bytes)
                          for p in plans], [('stream', 2, 2, 2, 65536), ('grouped', 8, 8, 7, 16384),
                                            ('paged', 19, 19, 18, 4096)])
        self.assertEqual((tail.pin.representation, tail.preflight_slots, tail.writer_edges, tail.writer_leaf_bytes),
                         ('log', 2, 2, 3))

        self.assertEqual(len(inspections), 1)
        self.assertEqual([(s.nodes, s.edges) for s in inspections[0]], [(2, 2), (2, 2)])

        self.assertEqual(len(switches), 1)
        both, limited = switches[0]
        self.assertEqual([r.axes for r in both.frontier], [
            (5, 20480, 5, 20480, 16384, 1), (4, 16384, 4, 16384, 32768, 2)])
        self.assertEqual(limited.frontier, both.frontier[:1])
        self.assertEqual(limited.rows[1].excluded_by, ('projection_bytes',))

        self.assertEqual(len(ranges), 1)
        exact, failures, failed, incomplete = ranges[0]
        for trace, outcome, reason in ((failed, 'failed', 'range attempt limit'),
                                       (incomplete, 'incomplete', 'trace attempt limit')):
            self.assertEqual((trace.outcome, trace.unobserved, trace.authority), (outcome, 1, 'none'))
            self.assertEqual((trace.attempts, trace.requested_bytes), (5, 20480))
            self.assertEqual([(s.outcome, s.verified_bytes, s.attempts, s.requested_bytes, s.unavailable)
                              for s in trace.samples],
                             [('verified', 1, 2, 8192, 1), (reason, None, 3, 12288, 2)])
        self.assertEqual(failures, ['range attempt limit', 'range byte limit'])
        self.assertEqual((exact.data, exact.leaf_visits, exact.attempts, exact.requested_bytes),
                         (b'ZA', 2, 4, 16384))

        self.assertEqual(len(growth), 1)
        published, fresh, following = growth[0]
        self.assertEqual(published.point.head, fresh.point.head)
        self.assertEqual([r.point.serial for r in growth[0]], [1, 0, 1])
        self.assertEqual((fresh.superseded_catalogs, following.superseded_catalogs),
                         (0, fresh.point.length))
        self.assertEqual((following.added_bytes, following.retained_bytes), (3, 6))

        self.assertEqual(len(recovery), 1)
        first, later = recovery[0]
        self.assertEqual({t.location: t.outcome for t in first.targets}, {
            'east': 'matched', 'west': 'target_unavailable', 'north': 'wrong_identity',
        })
        self.assertEqual((first.outstanding_bytes, later.outstanding_bytes), (8, 4))
        self.assertEqual((later.confirmed_bytes, later.missing_bytes, later.conflicting_bytes), (8, 0, 4))
        self.assertEqual((first.head, first.pins), (later.head, later.pins))
        self.assertEqual((first.authority, later.authority), ('none', 'none'))

        self.assertEqual(len(joint), 1)
        report, edited, tighter, fits, short, paged_length = joint[0]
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
        self.assertEqual((edited.outcome, edited.authority), ('complete', 'none'))
        self.assertEqual([r.axes for r in edited.rows],
                         [r.axes + (n,) for r, n in zip(report.rows, (8195, 234, 8195, 234), strict=True)])
        self.assertEqual(edited.frontier, (edited.rows[3],))
        step, = edited.rows[3].edits.steps
        self.assertEqual((step.requested_bytes, step.added_leaf_bytes, step.added_branch_bytes),
                         (3, 3, 231))
        self.assertEqual((tighter.outcome, tighter.authority, tighter.frontier),
                         ('infeasible', 'none', ()))
        self.assertEqual(tighter.rows[3].excluded_by, ('edit',))
        self.assertEqual((fits.outcome, fits.authority), ('complete', 'none'))
        self.assertEqual(fits.frontier, (fits.rows[3],))
        self.assertEqual(fits.rows[3].growth.file_length, paged_length)
        self.assertEqual((short.outcome, short.authority, short.frontier), ('infeasible', 'none', ()))
        self.assertEqual(short.rows[3].excluded_by, ('file_length',))
        for comparison in (fits, short):
            self.assertEqual([r.axes for r in comparison.rows], [r.axes for r in edited.rows])
            growth = [r.growth for r in comparison.rows]
            self.assertEqual(growth[:2], growth[2:])
            self.assertTrue(all(g.point.serial == g.superseded_catalogs == g.suffix == 0 for g in growth))
