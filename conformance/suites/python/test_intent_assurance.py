import unittest

from ozma_sdk.intent_assurance import evaluate, subject


class IntentAssurance(unittest.TestCase):
    def setUp(self):
        self.contract = dict(project='p', intent='i', revision='one', work='w', candidate='tree',
                             policy='policy', scope='repo', delegation='grant', implementer='writer',
                             objective='Recover', why='Avoid duplicate writes', level=2, repair_limit=1,
                             requirements=[dict(id='check', why='Prevent stale effects',
                                                capability='verify', external=False)])
        key = subject(self.contract)
        self.obs = dict(requirement='check', subject=key, evidence='test', status='passed',
                        observed_ms=5, expires_ms=20)
        self.review = dict(reviewer='critic', subject=key, evidence='report', verdict='pass',
                           fresh=True, adversarial=True, reproduced=True, distinct_model=False,
                           isolated=False, independent_tests=False, operational=False,
                           external=False, issued_ms=5, expires_ms=20)

    def assess(self, **kwargs):
        params = dict(now_ms=10, capabilities=['verify','review','repair'], repair_count=0,
                      delegation_current=True, paused=False)
        return evaluate(self.contract,[self.obs],[self.review],**(params|kwargs))

    def test_graph_and_expiry(self):
        result=self.assess()
        self.assertEqual(result['status'],'evidence_satisfied')
        self.assertFalse(result['dispatch_authorized'])
        self.assertIsNone(result['approval'])
        for source, _, target in result['edges']:
            self.assertIn(source,result['nodes'])
            self.assertIn(target,result['nodes'])
        expired=self.assess(now_ms=20)
        self.assertEqual([a['action'] for a in expired['actions']],['revalidate','review'])
        self.assertEqual(expired['next_id'],self.assess(now_ms=21)['next_id'])
        self.contract['why']='Different reason'
        self.assertEqual(self.assess()['actions'][0]['action'],'obtain')

    def test_holds_repair_and_ambiguity(self):
        self.review['verdict']='reject'
        self.assertEqual(self.assess()['actions'][0]['action'],'repair')
        self.assertEqual(self.assess(repair_count=1)['actions'][0]['action'],'escalate')
        self.obs['status']='unknown'
        self.assertEqual(self.assess(now_ms=25)['actions'][0]['action'],'reconcile')
        for control in ({'paused':True},{'delegation_current':False}):
            self.assertIsNone(self.assess(**control)['next_id'])
        self.obs['observed_ms']=12
        with self.assertRaises(ValueError):
            self.assess()

    def test_external_level_cannot_drop_operational_quorum(self):
        from ozma_sdk.assurance_review import assess_reviews
        a=dict(self.review,distinct_model=True,isolated=True,independent_tests=True,external=True,operational=True)
        params=dict(subject=a['subject'],implementer='writer',level=5,now_ms=10)
        self.assertEqual(assess_reviews([a],**params)['status'],'review_required')
        self.assertEqual(assess_reviews([a,dict(a,reviewer='second',evidence='other')],**params)['status'],'satisfied')
