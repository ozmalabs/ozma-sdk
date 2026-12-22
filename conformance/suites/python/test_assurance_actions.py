import unittest

from ozma_sdk.assurance_actions import plan_actions


class PlanActionsTests(unittest.TestCase):
    def setUp(self):
        self.req = {"id": "identity", "why": "bind subject", "capability": "verify", "external": False}

    def plan(self, observations=(), **kwargs):
        defaults=dict(subject='s1',now_ms=10,capabilities=['verify'],repair_count=0,repair_limit=1)
        return plan_actions([self.req], list(observations), **(defaults|kwargs))

    def test_missing_and_current_pass(self):
        self.assertEqual(self.plan(), [{"requirement": "identity", "why": "bind subject", "action": "obtain", "capability": "verify"}])
        obs = {"requirement": "identity", "subject": "s1", "status": "passed", "evidence": "receipt", "observed_ms": 2, "expires_ms": 10}
        self.assertEqual(self.plan([obs], now_ms=9), [])
        self.assertEqual(self.plan([obs])[0]['action'],'revalidate')
        self.req['external']=True
        self.assertEqual(self.plan([obs],now_ms=9,capabilities=[]),[])
        self.assertEqual(self.plan([obs])[0]['action'],'escalate')

    def test_expired_failed_unknown_and_budget(self):
        base = {"requirement": "identity", "subject": "s1", "status": "failed", "evidence": "bad", "observed_ms": 2, "expires_ms": 20}
        self.assertEqual(self.plan([dict(base, expires_ms=10)])[0]["action"], "revalidate")
        self.assertEqual(self.plan([base])[0]["action"], "repair")
        self.assertEqual(self.plan([dict(base, status="unknown")])[0]["action"], "reconcile")
        self.assertEqual(self.plan([base], repair_count=1)[0]["action"], "escalate")

    def test_stale_subject_and_unavailable_capability(self):
        obs = {"requirement": "identity", "subject": "old", "status": "passed", "evidence": "receipt", "observed_ms": 9, "expires_ms": 20}
        self.assertEqual(self.plan([obs])[0]["action"], "obtain")
        self.assertEqual(plan_actions([self.req], [], subject="s1", now_ms=10, capabilities=[], repair_count=0, repair_limit=0)[0]["action"], "escalate")

    def test_rejects_duplicate_requirement_and_ambiguous_latest(self):
        with self.assertRaises(ValueError):
            plan_actions([self.req, self.req], [], subject="s1", now_ms=1, capabilities=["verify"], repair_count=0, repair_limit=0)
        obs = {"requirement": "identity", "subject": "s1", "status": "passed", "evidence": "a", "observed_ms": 1, "expires_ms": 2}
        with self.assertRaises(ValueError):
            self.plan([obs, dict(obs, status="failed")])


if __name__ == "__main__":
    unittest.main()
