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
        verify(self.doc)

    def rejects(self, change, error=ValueError):
        doc = copy.deepcopy(self.doc)
        change(doc)
        with self.assertRaises(error):
            verify(doc)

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
        self.rejects(shared_pty)
        def foreign_scope(doc):
            doc['leases'][1]['scope'] = 'other'
        self.rejects(foreign_scope)
        def retired_holder(doc):
            doc['leases'][2]['holders'].append('infer-0')
        self.rejects(retired_holder)
        def unheld(doc):
            doc['leases'][0]['holders'] = []
        self.rejects(unheld)
        # A warm shared lease with no holders stays valid once nothing binds it.
        doc = copy.deepcopy(self.doc)
        doc['instances'][0]['bindings'] = [b for b in doc['instances'][0]['bindings'] if b['lease'] != 'keys']
        doc['leases'][0]['holders'] = []
        verify(doc)

    def test_instance_limits(self):
        def duplicate_key(doc):
            extra = copy.deepcopy(doc['instances'][1])
            extra.update(id='infer-2', bindings=[])
            doc['instances'].append(extra)
        self.rejects(duplicate_key)
        def over_limit(doc):
            for n in (2, 3):
                extra = copy.deepcopy(doc['instances'][1])
                extra.update(id=f'infer-{n}', key=f'session-{n}', bindings=[])
                doc['instances'].append(extra)
        self.rejects(over_limit)
        def accept_mismatch(doc):
            doc['dispatchers'][0]['trigger']['accept'] = 'shared-listener'
        self.rejects(accept_mismatch)

    def test_user_unit_names_owner(self):
        def ownerless(doc):
            del doc['units'][1]['user']
        self.rejects(ownerless, ValidationError)

    def test_systemd_reader_refuses_unknown(self):
        unit = (FIXTURES / 'sshd.socket').read_bytes()
        self.assertEqual(unit_observation(unit)['Socket'], {'ListenStream': ['22'], 'Accept': 'yes'})
        for extra in (b'ExecStart=/bin/x %i\n', b'[X-Vendor]\n', b'Future=1\n', b'After=a \\\n'):
            with self.subTest(extra=extra), self.assertRaises(Unsupported):
                unit_observation(unit + extra)
        self.assertEqual(unit_observation(b'[Unit]\nAfter=a b\nAfter=\nAfter=c\n')['Unit']['After'], ['c'])
