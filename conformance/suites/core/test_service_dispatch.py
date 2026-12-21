# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import sys
import unittest

from jsonschema import ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from service_dispatch import Unsupported, unit_observation, verify

FIXTURES = ROOT / 'conformance/roundtrip/fixtures'


class ServiceDispatch(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((FIXTURES / 'service-dispatch.json').read_text())

    def test_reference_dispatch(self):
        self.assert_dispatch_valid(self.doc)

    def assert_dispatch_valid(self, doc):
        try:
            verify(doc)
        except ValueError as error:
            self.fail(f'valid dispatch rejected: {error}')

    def observe_supported_unit(self, data):
        try:
            return unit_observation(data)
        except Unsupported as error:
            self.fail(f'supported unit rejected: {error}')

    def rejects(self, change, error=ValueError, reason=None):
        doc = copy.deepcopy(self.doc)
        change(doc)
        with self.assertRaises(error) as caught:
            verify(doc)
        if reason is not None:
            self.assertIn(reason, str(caught.exception))

    def add_infer(self, doc, n, key):
        # A complete running instance: shares the weights, holds its own context.
        extra = copy.deepcopy(doc['instances'][1])
        extra.update(id=f'infer-{n}', key=key, bindings=[
            {'resource': 'weights', 'lease': 'weights', 'reused': True},
            {'resource': 'ctx', 'lease': f'ctx-{n}', 'reused': False}])
        doc['instances'].append(extra)
        doc['leases'][2]['holders'].append(extra['id'])
        doc['leases'].append(dict(copy.deepcopy(doc['leases'][3]), id=f'ctx-{n}',
                                  scope=extra['id'], holders=[extra['id']]))

    def test_host_listener_cannot_claim_ozma_admission(self):
        def ozma(doc):
            doc['dispatchers'][0]['admission'] = 'ozma'
        self.rejects(ozma, ValidationError)
        def principal(doc):
            doc['dispatchers'][0]['trigger']['peerIdentity'] = 'mesh-principal'
        self.rejects(principal, ValidationError)
        def mesh(doc):
            doc['dispatchers'][0]['exposure'] = 'mesh'
        self.rejects(mesh, ValidationError)
        def no_unit(doc):
            del doc['dispatchers'][0]['unit']
        self.rejects(no_unit, ValidationError)

    def test_admitted_matches_admission(self):
        def invented(doc):
            doc['instances'][0]['admitted'] = [{'principal': {'mesh': 'home', 'id': 'eve'},
                                                'decision': {'mesh': 'home', 'id': 'dx'}}]
        self.rejects(invented)
        def missing(doc):
            doc['instances'][1]['admitted'] = []
        self.rejects(missing)

    def test_leases(self):
        def shared_pty(doc):
            doc['leases'][1]['holders'].append('infer-1')
        self.rejects(shared_pty, reason='not a running bound instance')
        def foreign_scope(doc):
            doc['leases'][1]['scope'] = 'other'
        self.rejects(foreign_scope, reason='exclusive lease scope')
        def retired_holder(doc):
            doc['leases'][2]['holders'].append('infer-0')
        self.rejects(retired_holder, reason='not a running bound instance')
        def unheld(doc):
            doc['leases'][0]['holders'] = []
        self.rejects(unheld, reason='is not a holder')
        def two_exclusive(doc):
            self.add_infer(doc, 2, 'session-b')
            doc['instances'][-1]['bindings'][1]['lease'] = 'ctx-1'
            doc['leases'][3]['holders'].append('infer-2')
            doc['leases'].pop()
        self.rejects(two_exclusive, reason='several holders')
        def unheld_foreign_scope(doc):
            self.retire_infer(doc)
            doc['leases'][3]['scope'] = 'ssh-1'
        self.rejects(unheld_foreign_scope, reason='exclusive lease scope')
        def outside_mesh(doc):
            doc['leases'][2]['scope'] = 'elsewhere'
        self.rejects(outside_mesh, reason='outside its mesh scope')
        def duplicate_claim(doc):
            doc['leases'].append(dict(copy.deepcopy(doc['leases'][2]), id='weights-2', holders=[]))
        self.rejects(duplicate_claim, reason='duplicate shared claim')
        def host_native_session_share(doc):
            doc['templates'][0]['resources'][0]['shareWithin'] = 'session'
            doc['leases'][0]['scope'] = {'mesh': 'home', 'id': 'ssh'}
        self.rejects(host_native_session_share, reason='outside its session scope')
        # Warm leases with no holders stay valid once nothing binds them.
        doc = copy.deepcopy(self.doc)
        self.retire_infer(doc)
        self.assert_dispatch_valid(doc)

    def test_session_and_principal_sharing_uses_full_reference(self):
        for domain in ('session', 'principal'):
            with self.subTest(domain=domain):
                doc = copy.deepcopy(self.doc)
                resource = next(r for r in doc['templates'][1]['resources'] if r['id'] == 'weights')
                resource['shareWithin'] = domain
                doc['leases'][2]['scope'] = copy.deepcopy(doc['instances'][1]['admitted'][0][domain])
                self.add_infer(doc, 2, 'session-b')
                self.assert_dispatch_valid(doc)
                doc['instances'][-1]['admitted'][0][domain]['mesh'] = 'elsewhere'
                with self.assertRaisesRegex(ValueError, f'outside its {domain} scope'):
                    verify(doc)
                doc['leases'][2]['scope'] = doc['leases'][2]['scope']['id']
                with self.assertRaisesRegex(ValueError, f'invalid {domain} scope representation'):
                    verify(doc)

                # Distinct leases cannot claim the same qualified scope, even warm.
                doc = copy.deepcopy(self.doc)
                resource = next(r for r in doc['templates'][1]['resources'] if r['id'] == 'weights')
                resource['shareWithin'] = domain
                doc['leases'][2]['scope'] = copy.deepcopy(doc['instances'][1]['admitted'][0][domain])
                duplicate = copy.deepcopy(doc['leases'][2])
                duplicate.update(id='weights-warm', holders=[])
                doc['leases'].append(duplicate)
                with self.assertRaisesRegex(ValueError, 'duplicate shared claim'):
                    verify(doc)

    def test_warm_shared_claims_allow_same_local_id_in_distinct_meshes(self):
        for domain in ('session', 'principal'):
            with self.subTest(domain=domain):
                doc = copy.deepcopy(self.doc)
                resource = next(r for r in doc['templates'][1]['resources'] if r['id'] == 'weights')
                resource['shareWithin'] = domain
                self.retire_infer(doc)
                identity = copy.deepcopy(doc['instances'][1]['admitted'][0][domain])
                doc['leases'][2]['scope'] = identity
                doc['leases'][2]['holders'] = []
                distinct_mesh = identity | {'mesh': 'away'}
                warm = copy.deepcopy(doc['leases'][2])
                warm.update(id='weights-away', scope=distinct_mesh, holders=[])
                doc['leases'].append(warm)
                self.assert_dispatch_valid(doc)
                warm['scope'] = identity.copy()
                with self.assertRaisesRegex(ValueError, 'duplicate shared claim'):
                    verify(doc)

    def retire_infer(self, doc):
        infer = doc['instances'][1]
        infer.update(state='retired', retiredAt=infer['lastUsedAt'], bindings=[])
        doc['leases'][2]['holders'] = doc['leases'][3]['holders'] = []

    def test_bindings_cover_template(self):
        def unbound(doc):
            doc['instances'][1]['bindings'].pop()
            doc['leases'][3]['holders'] = []
        self.rejects(unbound, reason='binds each template resource once')
        def unknown_lease(doc):
            doc['instances'][1]['bindings'][1]['lease'] = 'missing'
        self.rejects(unknown_lease, reason='has no matching lease')
        def wrong_resource(doc):
            doc['instances'][1]['bindings'][1]['lease'] = 'weights'
        self.rejects(wrong_resource, reason='has no matching lease')

    def test_instance_limits(self):
        doc = copy.deepcopy(self.doc)
        self.add_infer(doc, 2, 'session-b')
        self.assert_dispatch_valid(doc)
        self.rejects(lambda doc: self.add_infer(doc, 2, 'session-a'), reason='share a key')
        def over_limit(doc):
            for n in (2, 3):
                self.add_infer(doc, n, f'session-{n}')
        self.rejects(over_limit, reason='maxInstances')
        def singleton(doc):
            doc['templates'][1]['instanceKey'] = 'singleton'
            self.add_infer(doc, 2, 'session-b')
        self.rejects(singleton, reason='singleton')
        def accept_mismatch(doc):
            doc['dispatchers'][0]['trigger']['accept'] = 'shared-listener'
        self.rejects(accept_mismatch, reason='per-connection')

    def test_references(self):
        cases = {
            'unknown dispatcher': lambda d: d['instances'][1].update(dispatcher='nowhere'),
            'differs from its dispatcher': lambda d: d['instances'][1].update(template={'id': 'ssh', 'revision': '1'}),
            'unknown template revision': lambda d: d['dispatchers'][1]['template'].update(revision='9'),
            'unknown unit': lambda d: d['dispatchers'][0].update(unit='missing.socket'),
            'retires before it starts': lambda d: d['instances'][2].update(retiredAt=d['instances'][2]['startedAt'] - 1),
            'duplicate instance': lambda d: d['instances'].append(copy.deepcopy(d['instances'][2])),
            'duplicate lease': lambda d: d['leases'].append(copy.deepcopy(d['leases'][0])),
            'duplicate dispatcher': lambda d: d['dispatchers'].append(copy.deepcopy(d['dispatchers'][0])),
            'duplicate unit': lambda d: d['units'].append(copy.deepcopy(d['units'][0])),
            'duplicate template revision': lambda d: d['templates'].append(copy.deepcopy(d['templates'][0])),
            'duplicate resource': lambda d: d['templates'][0]['resources'].append(copy.deepcopy(d['templates'][0]['resources'][1])),
        }
        for reason, change in cases.items():
            with self.subTest(reason=reason):
                self.rejects(change, reason=reason)

    def test_user_unit_names_owner(self):
        def ownerless(doc):
            del doc['units'][1]['user']
        self.rejects(ownerless, ValidationError)

    def test_systemd_reader_refuses_unknown(self):
        with self.assertRaisesRegex(Unsupported, 'repeated scalar ExecStart'):
            unit_observation(b'[Service]\nExecStart=/bin/first\nExecStart=/bin/second\n')
        unit = (FIXTURES / 'sshd.socket').read_bytes()
        self.assertEqual(self.observe_supported_unit(unit)['Socket'], {'ListenStream': ['22'], 'Accept': 'yes'})

        for extra in (b'ExecStart=/bin/x %i\n', b'[X-Vendor]\n', b'Future=1\n', b'After=a \\\n'):
            with self.subTest(extra=extra), self.assertRaises(Unsupported):
                unit_observation(unit + extra)
        self.assertEqual(self.observe_supported_unit(b'[Unit]\nAfter=a b\nAfter=\nAfter=c\n')['Unit']['After'], ['c'])

    def test_systemd_line_delimiters_and_whitespace(self):
        for delimiter in (b'\r', b'\0'):
            with self.subTest(delimiter=delimiter), self.assertRaisesRegex(Unsupported, 'line 2: CR or NUL'):
                unit_observation(b'[Service]\nExecStart=/bin/true' + delimiter + b'User=root\n')
        self.assertEqual(self.observe_supported_unit(b'[Service]\nUser=example\v\n'),
                         {'Service': {'User': 'example\v'}})

    def test_host_native_shared_lease_requires_its_mesh(self):
        self.rejects(lambda doc: doc.pop('hostMesh'), reason='outside its mesh scope')
        self.rejects(lambda doc: doc.update(hostMesh='other'), reason='outside its mesh scope')
