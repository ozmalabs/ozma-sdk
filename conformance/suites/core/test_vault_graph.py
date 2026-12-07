# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from vault_graph import use_item, verify

FIXTURE = ROOT / 'conformance/roundtrip/fixtures/vault-graph.json'


PURPOSE = 'terminal:t.ssh'


class VaultGraph(unittest.TestCase):
    def setUp(self):
        self.graph = verify(json.loads(FIXTURE.read_text()))
        self.all = {(i['id'], m, PURPOSE) for i in self.graph['items'] for m in i['release']}
        self.open = {v['id'] for v in self.graph['vaults']}

    def use(self, item, mode, admitted=None, unlocked=None, purpose=PURPOSE, **pin):
        return use_item(self.graph, dict(item=item, mode=mode, purpose=purpose, **pin),
                        self.all if admitted is None else admitted,
                        self.open if unlocked is None else unlocked)

    def test_sign_only_keys_never_leave_the_holder(self):
        self.assertEqual(self.use('item.db1-deploy', 'sign-only')['status'], 'signed-at-holder')
        everything = {(i, m, PURPOSE) for i, _, _ in self.all for m in ('sign-only', 'secret', 'public')}
        self.assertEqual(self.use('item.db1-deploy', 'secret', admitted=everything), {'status': 'denied'})
        self.assertEqual(self.use('item.ssh-ca', 'secret', admitted=everything), {'status': 'denied'})

    def test_admission_is_per_mode_and_purpose(self):
        public_only = {('item.prod-hosts', 'public', PURPOSE)}
        self.assertEqual(self.use('item.prod-hosts', 'public', admitted=public_only)['status'], 'public-part')
        # Admission for one mode reveals nothing about other modes.
        self.assertEqual(self.use('item.prod-hosts', 'secret', admitted=public_only), {'status': 'denied'})
        self.assertEqual(self.use('item.prod-hosts', 'public', admitted=public_only, purpose='backup'),
                         {'status': 'denied'})
        with self.assertRaises(ValueError):
            self.use('item.prod-hosts', 'bogus')
        with self.assertRaises(ValueError):
            use_item(self.graph, {'mode': 'public', 'purpose': PURPOSE}, self.all, self.open)

    def test_admission_and_unlock_are_separate(self):
        denied = self.use('item.db1-sudo', 'secret', admitted=set())
        self.assertEqual(denied, self.use('item.nonexistent', 'secret'))
        self.assertEqual(denied, {'status': 'denied'})
        self.assertEqual(self.use('item.db1-sudo', 'secret', unlocked=set()),
                         {'status': 'locked', 'vault': 'vault.team'})
        # Lock is reported before revision for an admitted use.
        self.assertEqual(self.use('item.db1-sudo', 'secret', unlocked=set(), revision='old')['status'], 'locked')
        self.assertEqual(self.use('item.db1-sudo', 'secret')['status'], 'released-once')

    def test_pinned_revision_is_not_substituted(self):
        self.assertEqual(self.use('item.prod-hosts', 'public', revision='4')['status'], 'public-part')
        self.assertEqual(self.use('item.prod-hosts', 'public', revision='3')['status'], 'unavailable')

    def test_outcomes_carry_no_material(self):
        for item in self.graph['items']:
            for mode in item['release']:
                result = self.use(item['id'], mode)
                self.assertLessEqual(set(result), {'status', 'item', 'revision'})

    def test_structural_rules(self):
        pem = '-----BEGIN OPENSSH PRIVATE KEY-----'
        cases = [
            ('private key in publicPart', lambda g: g['items'][1].update(publicPart=pem)),
            ('token in publicPart', lambda g: g['items'][0].update(publicPart='ghp_abcdefghijklmnopqrstuvwxyz0123456789')),
            ('private key in nativeRef', lambda g: g['items'][1].update(nativeRef='-----BEGIN')),
            ('lowercase key in label value', lambda g: g['items'][1].update(labels={'k': 'private-key'})),
            ('label key with spaces', lambda g: g['items'][1].update(labels={'BEGIN OPENSSH PRIVATE KEY': 'x'})),
            ('item extensions', lambda g: g['items'][2].update(extensions={'example.x/1': {'password': 'hunter2'}})),
            ('age key in graph extensions', lambda g: g.update(extensions={'example.x/1': 'AGE-SECRET-KEY-1QQQ'})),
            ('password signs', lambda g: g['items'][2].update(release=['sign-only'])),
            ('token signs', lambda g: g['items'][2].update(kind='token', release=['sign-only'])),
            ('private key released', lambda g: g['items'][1].update(release=['secret'])),
            ('host trust secret', lambda g: g['items'][3].update(release=['secret'])),
            ('public without public part', lambda g: g['items'][4].update(release=['public'])),
            ('vault cannot sign', lambda g: g['vaults'][2].update(operations=['list', 'metadata'])),
            ('dangling vault', lambda g: g['items'][0].update(vault='vault.missing')),
            ('shared vault always unlocked', lambda g: g['vaults'][1]['custody'].update(unlock='none')),
            ('ozma vault claims device custody', lambda g: g['vaults'][0]['custody'].update(holder='device', unlock='none')),
            ('duplicate native item', lambda g: g['items'][2].update(nativeRef=g['items'][1]['nativeRef'])),
            ('private key blob as public key', lambda g: g['items'][0].update(publicPart='ssh-rsa b3BlbnNzaC1rZXktdjEAAAAA')),
            ('key type mismatch', lambda g: g['items'][0].update(publicPart='ssh-rsa ' + g['items'][0]['publicPart'].split()[1])),
            ('password in vault extensions', lambda g: g['vaults'][2].update(extensions={'example.x/1': {'pw': 'hunter2!'}})),
            ('free text in graph extensions', lambda g: g.update(extensions={'example.x/1': 'two words'})),
            ('ozma vault with OS unlock', lambda g: g['vaults'][0]['custody'].update(unlock='os-session')),
            ('duplicate id', lambda g: g['items'][1].update(id='vault.team')),
        ]
        for name, change in cases:
            with self.subTest(name):
                bad = copy.deepcopy(self.graph)
                change(bad)
                with self.assertRaises(Exception):
                    verify(bad)

    def test_ephemeral_ozma_store(self):
        graph = copy.deepcopy(self.graph)
        graph['vaults'][0]['custody']['unlock'] = 'ephemeral'
        verify(graph)
        self.assertEqual(use_item(graph, dict(item='item.ssh-ca', mode='sign-only', purpose=PURPOSE),
                                  self.all, set())['status'], 'signed-at-holder')

    def test_secret_members_are_not_schema_valid(self):
        bad = copy.deepcopy(self.graph)
        bad['items'][2]['value'] = 'hunter2'
        with self.assertRaises(Exception):
            verify(bad)

    def test_reference_adapter_applies_verify(self):
        import subprocess
        bad = copy.deepcopy(self.graph)
        bad['items'][0]['vault'] = 'vault.missing'
        result = subprocess.run([sys.executable, str(ROOT / 'conformance/roundtrip/reference.py'),
                                 'import', 'vault-graph/1'], input=json.dumps(bad).encode(),
                                capture_output=True)
        self.assertEqual((result.returncode, result.stdout), (2, b''))
