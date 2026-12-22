import unittest

from ozma_sdk.assurance_review import assess_reviews


def review(reviewer='r1', evidence='e1', **changes):
    item = {
        'reviewer': reviewer, 'subject': 's', 'verdict': 'pass',
        'fresh': True, 'adversarial': True, 'reproduced': True,
        'distinct_model': True, 'isolated': True, 'independent_tests': True,
        'operational': True, 'external': True, 'evidence': evidence,
        'issued_ms': 1, 'expires_ms': 100,
    }
    item.update(changes)
    return item


class AssuranceReviewTests(unittest.TestCase):
    def assess(self, reviews, level=1):
        return assess_reviews(reviews, subject='s', implementer='impl', level=level, now_ms=10)

    def test_levels_require_progressively_stronger_proof(self):
        weak = review(adversarial=False, reproduced=False, distinct_model=False,
                      isolated=False, independent_tests=False, operational=False,
                      external=False)
        self.assertEqual(self.assess([weak], 1)['status'], 'satisfied')
        self.assertEqual(self.assess([weak], 2)['status'], 'review_required')
        self.assertEqual(self.assess([review()], 3)['status'], 'satisfied')
        self.assertEqual(self.assess([review()], 4)['status'], 'review_required')
        self.assertEqual(self.assess([review('b', 'b'), review('a', 'a')], 4)['reviewers'], ['a', 'b'])
        self.assertEqual(self.assess([review(external=False)], 5)['status'], 'review_required')

    def test_i0_allows_implementer_only(self):
        self.assertEqual(self.assess([review('impl')], 0)['status'], 'satisfied')
        self.assertEqual(self.assess([review()], 0)['status'], 'review_required')

    def test_stale_and_wrong_subject_ignored(self):
        self.assertEqual(self.assess([review(expires_ms=9), review(subject='other')])['status'], 'review_required')

    def test_adverse_current_finding_cannot_be_outvoted(self):
        result = self.assess([review(), review('x', 'x', verdict='reject')])
        self.assertEqual(result['status'], 'repair_required')

    def test_same_evidence_is_not_independent(self):
        for pair in ([review('Alice','one'),review('alice','two')],
                     [review('a','LOG'),review('b','log')]):
            self.assertEqual(self.assess(pair,4)['status'],'review_required')
        self.assertEqual(self.assess([review('IMPL')],2)['status'],'review_required')
        with self.assertRaises(ValueError):
            self.assess([review(issued_ms=11)])
        self.assertEqual(self.assess([review(expires_ms=10)])['status'],'review_required')
        result = self.assess([review('a', 'same'), review('b', 'same')], 4)
        self.assertEqual(result['status'], 'review_required')
        self.assertIn('duplicate_evidence', result['reasons'])

    def test_rejects_malformed_input(self):
        for args in (([review(extra=True)], 1), ([review(fresh=1)], 1), ([review()], True), (None, 1)):
            with self.subTest(args=args), self.assertRaises((TypeError, ValueError)):
                self.assess(args[0], args[1])


if __name__ == '__main__':
    unittest.main()
