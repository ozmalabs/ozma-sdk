# SPDX-License-Identifier: MIT
"""Boot-integrity claims: envelope contradictions and a pinned relying party.

The reference cannot verify attestations, signers, boot state, Control
decisions or data-disposition receipts. It checks that a record does not
contradict itself and that weak or stale claims never satisfy a control.
"""
import copy
import json
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from boot_integrity import SCHEMA, relies, verify

VECTORS = {v['name']: v['document'] for v in
           json.loads((ROOT / 'conformance/golden/boot-integrity-claim-v1.json').read_text())}
PROTECTED = VECTORS['appraised protected active generation with fallback']
SELF = VECTORS['self-reported protected without appraisal']
DEV = VECTORS['development transition with verified reseal duty']
FLEX = VECTORS['flexible mode with a trial generation selected but not booted']
ROLLBACK = VECTORS['A/B rollback after failed trial boots']
T0 = PROTECTED['observation']['observedAt']
VERIFIERS = {('verifier-1', 'provider-coreboot')}
POLICY = PROTECTED['appraisal']['policy']
IMAGES = {('sha256:' + 'a' * 64, 'trust-1', 'signer-4'), ('sha256:' + 'b' * 64, 'trust-1', 'signer-4')}


def trusted(doc, mode='protected', now=T0 + 2000):
    return relies(doc, now, mode, VERIFIERS, POLICY, IMAGES)


class BootIntegrityClaim(unittest.TestCase):
    def test_vectors_verify(self):
        Draft202012Validator.check_schema(json.loads(SCHEMA.read_text()))
        for name, doc in VECTORS.items():
            with self.subTest(name):
                verify(doc)

    def rejects(self, base, change, message, error=ValueError):
        doc = copy.deepcopy(base)
        change(doc)
        with self.assertRaises(error) as caught:
            verify(doc)
        if error is ValueError:
            self.assertIn(message, str(caught.exception))
        return doc

    def test_single_claim_status(self):
        # Appraisal exists exactly when an appraiser produced a result.
        self.rejects(PROTECTED, lambda d: d['claim'].update(status='self_reported'), '', ValidationError)
        self.rejects(SELF, lambda d: d.update(appraisal=PROTECTED['appraisal']), '', ValidationError)
        self.rejects(PROTECTED, lambda d: d.pop('appraisal'), '', ValidationError)
        self.rejects(SELF, lambda d: d['claim'].update(mode='unknown', status='appraised')
                     or d.update(appraisal=PROTECTED['appraisal']), 'unknown mode cannot be appraised')

    def test_observation_window(self):
        self.rejects(PROTECTED, lambda d: d['observation'].update(validUntil=T0), 'inverted')
        self.rejects(PROTECTED, lambda d: d['observation'].update(observedAt='yesterday'), '', ValidationError)
        self.rejects(PROTECTED, lambda d: d['appraisal'].update(appraisedAt=T0 - 1), 'outside the observation window')

    def test_generation_roles(self):
        def standby_is_active(d):
            d['generations'][1]['id'] = 'gen-12'
        self.rejects(PROTECTED, standby_is_active, 'more than one role')
        def two_active(d):
            d['generations'][1]['role'] = 'active'
        self.rejects(PROTECTED, two_active, 'exactly one active')
        def no_active(d):
            d['generations'][0]['role'] = 'trial'
        self.rejects(PROTECTED, no_active, 'exactly one active')
        def unsupported_digest(d):
            d['generations'][0]['digest'] = 'md5:' + 'a' * 32
        self.rejects(PROTECTED, unsupported_digest, 'unsupported digest')
        def uncovered(d):
            d['generations'][0]['bootEvidence'] = [{'mesh': 'x', 'id': 'y'}]
        self.rejects(PROTECTED, uncovered, 'not covered by the appraisal')
        def unbound(d):
            del d['generations'][0]['bootEvidence']
        self.rejects(PROTECTED, unbound, 'needs boot evidence')

    def test_trial_is_not_active(self):
        # A selected trial generation is not the booted one.
        self.assertTrue(relies(FLEX, T0 + 2000, 'flexible', VERIFIERS, POLICY, IMAGES))
        trial_only = {('sha256:' + 'b' * 64, 'trust-1', 'signer-4')}
        self.assertFalse(relies(FLEX, T0 + 2000, 'flexible', VERIFIERS, POLICY, trial_only))
        def claims_trial(d):
            d['transitions'][0]['status'] = 'verified'
        self.rejects(FLEX, claims_trial, 'disagrees with the claimed mode or active generation')

    def test_transitions(self):
        self.rejects(PROTECTED, lambda d: d['transitions'][0].update(to=d['transitions'][0]['from']), 'changes nothing')
        self.rejects(DEV, lambda d: d['transitions'][0]['to'].update(mode='protected'), 'keeps the same mode')
        self.rejects(PROTECTED, lambda d: d['transitions'][0].update(receipts=[]), 'needs enforcement receipts')
        self.rejects(PROTECTED, lambda d: d['transitions'][0].update(base='gen-10'), 'base must be the prior')
        self.rejects(PROTECTED, lambda d: d['transitions'][0].update(recordedAt=T0 + 1), 'after this observation')
        self.rejects(DEV, lambda d: d['transitions'][0]['to'].update(mode='flexible'), 'disagrees with the claimed')
        self.rejects(PROTECTED, lambda d: d['transitions'].append(copy.deepcopy(d['transitions'][0])), 'duplicate transition')
        # A transition cannot be authorized without approval, decision and policy.
        for field in ('approval', 'decision', 'policies'):
            self.rejects(PROTECTED, lambda d: d['transitions'][0].pop(field), '', ValidationError)

    def test_rollback_keeps_reason_and_prior_identity(self):
        self.assertTrue(trusted(ROLLBACK))
        self.rejects(ROLLBACK, lambda d: d['transitions'][1].pop('rollbackReason'), '', ValidationError)
        self.rejects(PROTECTED, lambda d: d['transitions'][0].update(rollbackReason='x'), '', ValidationError)
        standby, = [g for g in ROLLBACK['generations'] if g['role'] == 'standby']
        self.assertEqual(standby['id'], ROLLBACK['transitions'][0]['to']['generation'])

    def test_data_duties(self):
        def blocked(d):
            d['transitions'][0]['duties'][0].update(outcome='blocked', evidence=[])
        self.rejects(DEV, blocked, 'blocked duty must deny or hold')
        doc = copy.deepcopy(DEV)
        blocked(doc)
        doc['transitions'][0]['status'] = 'denied'
        # A blocked duty that denies the transition is a valid, honest record.
        verify(doc)
        self.assertFalse(relies(doc, T0 + 2000, 'development', {('verifier-1', 'local-mode-provider')},
                                DEV['appraisal']['policy'], {('sha256:' + 'c' * 64, 'local-dev', 'key-2')})
                         and doc['transitions'][0]['status'] == 'verified')
        def pending(d):
            d['transitions'][0]['duties'][0]['outcome'] = 'pending'
        self.rejects(DEV, pending, 'verified before it applies')
        def unevidenced(d):
            d['transitions'][0]['duties'][0]['evidence'] = []
        self.rejects(DEV, unevidenced, 'has no evidence')

    def test_flexible_names_its_controls(self):
        self.rejects(FLEX, lambda d: d['claim'].pop('effectiveControls'), '', ValidationError)
        self.rejects(PROTECTED, lambda d: d['claim'].update(effectiveControls=FLEX['claim']['effectiveControls']),
                     'only to flexible')

    def test_relying_party(self):
        self.assertTrue(trusted(PROTECTED))
        cases = {
            'self-report': SELF,
            'stale': None,
            'revoked': copy.deepcopy(PROTECTED),
            'untrusted verifier': copy.deepcopy(PROTECTED),
            'other policy revision': copy.deepcopy(PROTECTED),
            'wrong active digest': copy.deepcopy(PROTECTED),
            'wrong signer': copy.deepcopy(PROTECTED),
            'development for protected': DEV,
            'unknown mode': copy.deepcopy(SELF),
            'namespaced mode': copy.deepcopy(PROTECTED),
            'uncertain transition': copy.deepcopy(PROTECTED),
            'invalid record': copy.deepcopy(PROTECTED),
        }
        cases['revoked']['observation']['revocation']['state'] = 'revoked'
        cases['untrusted verifier']['appraisal']['verifier']['id'] = 'other'
        cases['other policy revision']['appraisal']['policy']['revision'] = '9'
        cases['wrong active digest']['generations'][0]['digest'] = 'sha256:' + 'd' * 64
        cases['wrong signer']['generations'][0]['signer']['id'] = 'signer-5'
        cases['unknown mode']['claim']['mode'] = 'unknown'
        cases['namespaced mode']['claim']['mode'] = 'example.vendor/protected'
        cases['namespaced mode']['transitions'][0]['to']['mode'] = 'example.vendor/protected'
        uncertain = copy.deepcopy(PROTECTED['transitions'][0])
        uncertain.update(id='activate-13', status='uncertain', to={'mode': 'protected', 'generation': 'gen-13'},
                         base='gen-12', **{'from': {'mode': 'protected', 'generation': 'gen-12'}})
        cases['uncertain transition']['transitions'].append(uncertain)
        cases['invalid record']['observation']['validUntil'] = T0
        for name, doc in cases.items():
            with self.subTest(name):
                if name == 'stale':
                    self.assertFalse(trusted(PROTECTED, now=T0 + 300000))
                elif name == 'namespaced mode':
                    verify(doc)
                    self.assertFalse(relies(doc, T0 + 2000, 'example.vendor/protected', VERIFIERS, POLICY, IMAGES))
                    self.assertFalse(trusted(doc))
                else:
                    self.assertFalse(trusted(doc))
        # Development can be relied on as development, never as protected.
        dev_verifier = {('verifier-1', 'local-mode-provider')}
        self.assertTrue(relies(DEV, T0 + 2000, 'development', dev_verifier, DEV['appraisal']['policy'],
                               {('sha256:' + 'c' * 64, 'local-dev', 'key-2')}))

    def test_extensions_are_namespaced(self):
        doc = copy.deepcopy(PROTECTED)
        doc['extensions'] = {'example.vendor/note': {'x': 1}}
        verify(doc)
        self.rejects(PROTECTED, lambda d: d.update(extensions={'note': 1}), '', ValidationError)
        self.rejects(PROTECTED, lambda d: d.update(other=1), '', ValidationError)


if __name__ == '__main__':
    unittest.main()
