# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_rationale as rationale


def document():
    return {
        'schema': rationale.DOCUMENT_SCHEMA,
        'drafts': ['draft.alpha', 'draft.beta', 'draft.orphan'],
        'records': [
            {'id': 'principle.stable', 'kind': 'principle', 'version': 1,
             'rationale': 'Preserve explicit ownership.', 'references': ['draft.alpha']},
            {'id': 'decision.revised', 'kind': 'decision', 'version': 2,
             'rationale': 'Adopt the reviewed constraint.', 'references': ['draft.beta'],
             'supersedes': ['decision.initial']},
            {'id': 'decision.initial', 'kind': 'decision', 'version': 1,
             'references': []},
        ],
    }


class SDKRationale(unittest.TestCase):
    def test_missing_text_is_distinct_from_invalid_values(self):
        value = document()
        for text in (None, '', '  '):
            value['records'][2]['rationale'] = text
            self.assertEqual(rationale.check_rationale(value)['missing_rationale'], ['decision.initial'])
        for bad in (False, 0, [], {}):
            value['records'][2]['rationale'] = bad
            with self.assertRaisesRegex(ValueError, 'string or null'):
                rationale.check_rationale(value)
        for token in ('NaN', 'Infinity', '-Infinity'):
            with self.assertRaisesRegex(ValueError, 'invalid JSON constant'):
                rationale.parse_document('{"rationale":' + token + '}')

    def test_reports_only_explicit_missing_rationale_and_unreferenced_drafts(self):
        value = document()
        self.assertEqual(rationale.check_rationale(value), {
            'missing_rationale': ['decision.initial'],
            'unreferenced_drafts': ['draft.orphan'],
        })
        # Names and rationale text do not create a relationship to draft.orphan.
        value['records'][0]['rationale'] = 'This mentions draft.orphan, without referencing it.'
        self.assertEqual(rationale.check_rationale(value)['unreferenced_drafts'], ['draft.orphan'])

    def test_json_parser_rejects_duplicate_members_at_any_depth(self):
        for text in (
            '{"schema":"org.ozma.sdk-rationale/1","schema":"org.ozma.sdk-rationale/1","drafts":[],"records":[]}',
            '{"schema":"org.ozma.sdk-rationale/1","drafts":[],"records":[{"id":"x","id":"y"}]}',
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'duplicate JSON member'):
                rationale.parse_document(text)

    def test_duplicate_record_and_draft_ids_rejected(self):
        value = document()
        value['records'].append(copy.deepcopy(value['records'][0]))
        with self.assertRaisesRegex(ValueError, 'duplicate record ID'):
            rationale.check_rationale(value)

        value = document()
        value['drafts'].append('draft.alpha')
        with self.assertRaisesRegex(ValueError, 'duplicate identifiers'):
            rationale.check_rationale(value)

    def test_dangling_explicit_draft_and_supersession_references_rejected(self):
        value = document()
        value['records'][0]['references'] = ['draft.missing']
        with self.assertRaisesRegex(ValueError, 'dangling draft reference'):
            rationale.check_rationale(value)

        value = document()
        value['records'][1]['supersedes'] = ['decision.missing']
        with self.assertRaisesRegex(ValueError, 'dangling supersession'):
            rationale.check_rationale(value)

    def test_supersession_cycles_rejected(self):
        value = document()
        value['records'][2]['supersedes'] = ['decision.revised']
        with self.assertRaisesRegex(ValueError, 'cyclic supersession'):
            rationale.check_rationale(value)

    def test_record_kinds_versions_shapes_and_duplicate_references_are_checked(self):
        mutations = []
        bad = document()
        bad['records'][0]['kind'] = 'unknown'
        mutations.append(bad)
        bad = document()
        bad['records'][0]['version'] = True
        mutations.append(bad)
        bad = document()
        bad['records'][0]['references'] = ['draft.alpha', 'draft.alpha']
        mutations.append(bad)
        bad = document()
        bad['records'][0]['unrecognized'] = 'no inference'
        mutations.append(bad)
        for value in mutations:
            with self.subTest(value=value), self.assertRaises(ValueError):
                rationale.check_rationale(value)

    def test_json_entry_point_reports_same_explicit_analysis(self):
        text = json.dumps(document())
        self.assertEqual(rationale.analyze_json(text), rationale.check_rationale(document()))
        with self.assertRaisesRegex(ValueError, 'invalid rationale JSON'):
            rationale.analyze_json('{')


if __name__ == '__main__':
    unittest.main()
