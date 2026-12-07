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


class VaultGraph(unittest.TestCase):
    def setUp(self):
        self.graph = verify(json.loads(FIXTURE.read_text()))
        self.all = {i['id'] for i in self.graph['items']}
        self.open = {v['id'] for v in self.graph['vaults']}

    def use(self, item, mode, admitted=None, unlocked=None, **pin):
        return use_item(self.graph, dict(item=item, mode=mode, **pin),
                        self.all if admitted is None else admitted,
                        self.open if unlocked is None else unlocked)

    def test_sign_only_keys_never_leave_the_holder(self):
        self.assertEqual(self.use('item.db1-deploy', 'sign-only')['status'], 'signed-at-holder')
        self.assertEqual(self.use('item.db1-deploy', 'secret')['status'], 'refused')
        self.assertEqual(self.use('item.ssh-ca', 'secret')['status'], 'refused')

    def test_admission_and_unlock_are_separate(self):
        denied = self.use('item.db1-sudo', 'secret', admitted=set())
        self.assertEqual(denied, self.use('item.nonexistent', 'secret'))
        self.assertEqual(denied, {'status': 'denied'})
        self.assertEqual(self.use('item.db1-sudo', 'secret', unlocked=set()),
                         {'status': 'locked', 'vault': 'vault.team'})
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
        cases = [
            ('private key in record', lambda g: g['items'][1].update(publicPart='-----BEGIN OPENSSH PRIVATE KEY-----')),
            ('password signs', lambda g: g['items'][2].update(release=['sign-only'])),
            ('host trust secret', lambda g: g['items'][3].update(release=['secret'])),
            ('vault cannot reveal', lambda g: g['items'][4].update(release=['secret'])),
            ('dangling vault', lambda g: g['items'][0].update(vault='vault.missing')),
            ('always-unlocked shared vault', lambda g: g['vaults'][1]['custody'].update(unlock='none')),
            ('duplicate id', lambda g: g['items'][1].update(id='vault.team')),
        ]
        for name, change in cases:
            with self.subTest(name):
                bad = copy.deepcopy(self.graph)
                change(bad)
                with self.assertRaises(Exception):
                    verify(bad)

    def test_secret_members_are_not_schema_valid(self):
        bad = copy.deepcopy(self.graph)
        bad['items'][2]['value'] = 'hunter2'
        with self.assertRaises(Exception):
            verify(bad)
