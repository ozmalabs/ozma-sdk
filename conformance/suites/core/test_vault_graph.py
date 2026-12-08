# SPDX-License-Identifier: MIT
import base64
import copy
import json
import struct
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from jsonschema import Draft202012Validator, ValidationError
from vault_graph import SCHEMA, advisories, use_item, verify

FIXTURE = ROOT / 'conformance/roundtrip/fixtures/vault-graph.json'


PURPOSE = 'terminal:t.ssh'
SCHEMA_ONLY = Draft202012Validator(json.loads(SCHEMA.read_text()))


def blob(*fields):
    return base64.b64encode(b''.join(struct.pack('>I', len(f)) + f for f in fields)).decode()


ED = blob(b'ssh-ed25519', bytes(range(32)))
POINT = b'\x04' + bytes(64)
SK_ECDSA = blob(b'sk-ecdsa-sha2-nistp256@openssh.com', b'nistp256', POINT, b'ssh:')
SK_ED = blob(b'sk-ssh-ed25519@openssh.com', bytes(32), b'ssh:')
HASHED = '|1|' + base64.b64encode(bytes(20)).decode() + '|' + base64.b64encode(bytes(range(20))).decode()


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
        with self.assertRaisesRegex(ValueError, 'malformed vault use request'):
            self.use('item.prod-hosts', 'bogus')
        with self.assertRaisesRegex(ValueError, 'malformed vault use request'):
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
        hidden = blob(b'ssh-ed25519', bytes(32), pem.encode())
        key = lambda value: lambda g: g['items'][0].update(publicPart=value)
        host = lambda value: lambda g: g['items'][3].update(publicPart=value)
        # (name, mutation, rejected by the JSON Schema alone?)
        cases = [
            ('private key in publicPart', lambda g: g['items'][1].update(publicPart=pem), True),
            ('token in publicPart', key('ghp_abcdefghijklmnopqrstuvwxyz0123456789'), True),
            ('private key in nativeRef', lambda g: g['items'][1].update(nativeRef='-----BEGIN'), False),
            ('lowercase key in label value', lambda g: g['items'][1].update(labels={'k': 'private-key'}), False),
            ('label key with spaces', lambda g: g['items'][1].update(labels={'BEGIN OPENSSH PRIVATE KEY': 'x'}), True),
            ('item extensions', lambda g: g['items'][2].update(extensions={'example.x/1': {'password': 'hunter2'}}), True),
            ('age key in graph extensions', lambda g: g.update(extensions={'example.x/1': 'AGE-SECRET-KEY-1QQQ'}), False),
            ('password signs', lambda g: g['items'][2].update(release=['sign-only']), True),
            ('token signs', lambda g: g['items'][2].update(kind='token', release=['sign-only']), True),
            ('private key released', lambda g: g['items'][1].update(release=['secret']), True),
            ('host trust secret', lambda g: g['items'][3].update(release=['secret']), True),
            ('public without public part', lambda g: g['items'][4].update(release=['public']), True),
            ('vault cannot sign', lambda g: g['vaults'][2].update(operations=['list', 'metadata']), False),
            ('dangling vault', lambda g: g['items'][0].update(vault='vault.missing'), False),
            ('shared vault always unlocked', lambda g: g['vaults'][1]['custody'].update(unlock='none'), True),
            ('ozma vault claims device custody',
             lambda g: g['vaults'][0]['custody'].update(holder='device', unlock='none'), True),
            ('duplicate native item', lambda g: g['items'][2].update(nativeRef=g['items'][1]['nativeRef']), False),
            ('private key blob as public key', key('ssh-rsa b3BlbnNzaC1rZXktdjEAAAAA'), False),
            ('key type mismatch', key('ssh-rsa ' + ED), False),
            ('private key after a valid key', key('ssh-ed25519 ' + hidden), False),
            ('type string without key', key('ssh-ed25519 ' + blob(b'ssh-ed25519')), False),
            ('oversized ed25519 key', key('ssh-ed25519 ' + blob(b'ssh-ed25519', bytes(64))), False),
            ('authorized_keys options on a key', key('restrict ssh-ed25519 ' + ED), True),
            ('host line on a key item', key('db1 ssh-ed25519 ' + ED), True),
            ('key line on host trust', host('ssh-ed25519 ' + ED), True),
            ('public key on a password', lambda g: g['items'][2].update(publicPart='ssh-ed25519 ' + ED), True),
            ('password in vault extensions', lambda g: g['vaults'][2].update(extensions={'example.x/1': {'pw': 'hunter2!'}}), True),
            ('free text in graph extensions', lambda g: g.update(extensions={'example.x/1': 'two words'}), True),
            ('free text in location', lambda g: g['vaults'][0].update(location='hunter2 correct horse'), True),
            ('free text in item revision', lambda g: g['items'][2].update(revision='my password is hunter2'), True),
            ('long blob in graph revision', lambda g: g.update(revision='b3BlbnNzaC1rZXktdjE' * 10), True),
            ('ozma vault with OS unlock', lambda g: g['vaults'][0]['custody'].update(unlock='os-session'), True),
            ('duplicate id', lambda g: g['items'][1].update(id='vault.team'), False),
        ]
        for name, change, by_schema in cases:
            with self.subTest(name):
                bad = copy.deepcopy(self.graph)
                change(bad)
                self.assertEqual(not SCHEMA_ONLY.is_valid(bad), by_schema)
                with self.assertRaises(ValidationError if by_schema else ValueError):
                    verify(bad)

    def test_public_forms_accepted(self):
        forms = [
            (0, 'ssh-ed25519 ' + ED + ' ca@example'),
            (0, 'sk-ecdsa-sha2-nistp256@openssh.com ' + SK_ECDSA),
            (0, 'sk-ssh-ed25519@openssh.com ' + SK_ED + ' yubikey'),
            (0, 'SHA256:' + 'A' * 43),
            (3, HASHED + ' ssh-ed25519 ' + ED),
            (3, '@cert-authority *.prod.example ssh-ed25519 ' + ED),
            (3, '*.prod.example,!bastion.prod.example ssh-ed25519 ' + ED),
            (3, '[db1.prod.example]:2222 ssh-ed25519 ' + ED + ' rotated-2026'),
        ]
        for index, value in forms:
            with self.subTest(value[:40]):
                graph = copy.deepcopy(self.graph)
                graph['items'][index]['publicPart'] = value
                verify(graph)

    def test_malformed_request_types(self):
        for request in [dict(item='item.prod-hosts', mode='public', purpose=['x']),
                        dict(item='item.prod-hosts', mode='public', purpose=''),
                        dict(item='item.prod-hosts', mode='public', purpose=PURPOSE, revision=['4'])]:
            with self.subTest(request), self.assertRaisesRegex(ValueError, 'malformed vault use request'):
                use_item(self.graph, request, self.all, self.open)

    def test_ephemeral_ozma_store(self):
        graph = copy.deepcopy(self.graph)
        graph['vaults'][0]['custody']['unlock'] = 'ephemeral'
        verify(graph)
        self.assertEqual(use_item(graph, dict(item='item.ssh-ca', mode='sign-only', purpose=PURPOSE),
                                  self.all, set())['status'], 'signed-at-holder')

    def test_secret_members_are_not_schema_valid(self):
        bad = copy.deepcopy(self.graph)
        bad['items'][2]['value'] = 'hunter2'
        with self.assertRaises(ValidationError):
            verify(bad)

    def test_release_required_and_base_enum(self):
        schema = json.loads(SCHEMA.read_text())
        item = copy.deepcopy(self.graph['items'][0])
        validator = Draft202012Validator({'$defs': schema['$defs'], '$ref': '#/$defs/item'})
        errors = list(validator.iter_errors(item | {'release': ['future-required-release']}))
        self.assertTrue(any(e.validator == 'enum' and list(e.path) == ['release', 0]
                            and list(e.schema_path) == ['properties', 'release', 'items', 'enum']
                            for e in errors), errors)
        del item['release']
        errors = list(validator.iter_errors(item))
        self.assertTrue(any(e.validator == 'required' and list(e.path) == [] for e in errors), errors)

    def test_reference_adapter_applies_verify(self):
        import subprocess
        bad = copy.deepcopy(self.graph)
        bad['items'][0]['vault'] = 'vault.missing'
        result = subprocess.run([sys.executable, str(ROOT / 'conformance/roundtrip/reference.py'),
                                 'import', 'vault-graph/1'], input=json.dumps(bad).encode(),
                                capture_output=True)
        self.assertEqual((result.returncode, result.stdout), (2, b''))


class KeyAdvisories(unittest.TestCase):
    def setUp(self):
        self.graph = verify(json.loads(FIXTURE.read_text()))

    def codes(self, public_part, index=0):
        graph = copy.deepcopy(self.graph)
        graph['items'][index]['publicPart'] = public_part
        before = json.dumps(graph)
        found = advisories(graph)
        self.assertEqual(json.dumps(graph), before)
        return {a['code'] for a in found if a['item'] == graph['items'][index]['id']}

    def test_p256_is_flagged(self):
        p256 = blob(b'ecdsa-sha2-nistp256', b'nistp256', POINT)
        self.assertEqual(self.codes('ecdsa-sha2-nistp256 ' + p256), {'quantum-vulnerable', 'below-cnsa-1'})
        self.assertEqual(self.codes('sk-ecdsa-sha2-nistp256@openssh.com ' + SK_ECDSA),
                         {'quantum-vulnerable', 'below-cnsa-1'})
        self.assertEqual(self.codes('@cert-authority *.example ecdsa-sha2-nistp256 ' + p256, index=3),
                         {'quantum-vulnerable', 'below-cnsa-1'})

    def test_every_classical_key_is_quantum_vulnerable(self):
        p384 = blob(b'ecdsa-sha2-nistp384', b'nistp384', b'\x04' + bytes(96))
        self.assertEqual(self.codes('ecdsa-sha2-nistp384 ' + p384), {'quantum-vulnerable'})
        self.assertEqual(self.codes('ssh-ed25519 ' + ED), {'quantum-vulnerable', 'below-cnsa-1'})
        self.assertEqual(self.codes('sk-ssh-ed25519@openssh.com ' + SK_ED),
                         {'quantum-vulnerable', 'below-cnsa-1'})
        p521 = blob(b'ecdsa-sha2-nistp521', b'nistp521', b'\x04' + bytes(132))
        self.assertEqual(self.codes('ecdsa-sha2-nistp521 ' + p521), {'quantum-vulnerable', 'below-cnsa-1'})

    def test_advisory_records_are_exact(self):
        graph = copy.deepcopy(self.graph)
        graph['items'][0]['publicPart'] = 'ssh-ed25519 ' + ED
        item = graph['items'][0]['id']
        self.assertEqual([a for a in advisories(graph) if a['item'] == item], [
            {'item': item, 'code': 'quantum-vulnerable', 'algorithm': 'ssh-ed25519'},
            {'item': item, 'code': 'below-cnsa-1', 'algorithm': 'ssh-ed25519'}])

    def test_rsa_floor_counts_bits(self):
        short = blob(b'ssh-rsa', b'\x01\x00\x01', b'\x7f' + b'\xff' * 255)
        with self.assertRaisesRegex(ValueError, '2048 bits'):
            self.codes('ssh-rsa ' + short)
        rsa = lambda bits: blob(b'ssh-rsa', b'\x01\x00\x01', b'\x00' + b'\xff' * (bits // 8))
        self.assertEqual(self.codes('ssh-rsa ' + rsa(2048)), {'quantum-vulnerable', 'below-cnsa-1'})
        self.assertEqual(self.codes('ssh-rsa ' + rsa(3072)), {'quantum-vulnerable'})

    def test_unknown_algorithm_is_reported(self):
        self.assertEqual(self.codes('SHA256:' + 'A' * 43), {'algorithm-unknown'})
        found = advisories(copy.deepcopy(self.graph))
        self.assertIn({'item': 'item.laptop-key', 'code': 'algorithm-unknown'}, found)
        self.assertFalse([a for a in found if a['item'] == 'item.db1-sudo'])

    def test_rsa_size_ignores_trailing_bytes(self):
        rsa = blob(b'ssh-rsa', b'\x01\x00\x01', b'\x00' + b'\xff' * 256) + ''
        padded = base64.b64encode(base64.b64decode(rsa) + struct.pack('>I', 128) + bytes(128)).decode()
        with self.assertRaisesRegex(ValueError, 'key type does not match its encoding'):
            self.codes('ssh-rsa ' + padded)
        top_bit_low = blob(b'ssh-rsa', b'\x01\x00\x01', b'\x7f' + b'\xff' * 383)
        self.assertIn('below-cnsa-1', self.codes('ssh-rsa ' + top_bit_low))

    def test_hybrid_and_certificate_types_are_declared_gaps(self):
        for name in ('ssh-mldsa44-ed25519', 'ssh-mldsa87-p384', 'ssh-ed25519-cert-v01@openssh.com'):
            graph = copy.deepcopy(self.graph)
            graph['items'][0]['publicPart'] = name + ' ' + ED
            with self.subTest(name), self.assertRaises(ValidationError):
                verify(graph)
        from vault_graph import check_public_part
        for kind, line in [('ssh-key', 'ssh-mldsa44-ed25519 ' + ED),
                           ('ssh-key', 'ssh-mldsa87-p384 ' + ED),
                           ('ssh-key', 'ssh-ed25519-cert-v01@openssh.com ' + ED),
                           ('host-trust', '@cert-authority *.example ssh-mldsa44-ed25519 ' + ED),
                           ('host-trust', 'host.example ssh-ed25519-cert-v01@openssh.com ' + ED)]:
            with self.subTest(line), self.assertRaisesRegex(ValueError, 'not supported by this draft'):
                check_public_part(kind, line)
