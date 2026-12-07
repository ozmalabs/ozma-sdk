# SPDX-License-Identifier: MIT
import base64
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

from jsonschema import ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from device_management import NotEvaluable, targeted, verify
from directory_ir import projection

FIXTURE = ROOT / 'conformance/roundtrip/fixtures/device-management.json'


def graph_page(collection, rows, owner=None):
    data = json.dumps({'value': rows}).encode()
    doc = dict(name='p', kind='graph', scope='tenant-A', collection=collection,
               bytes=base64.b64encode(data).decode(), sha256=hashlib.sha256(data).hexdigest())
    if owner:
        doc['owner'] = owner
    return projection([doc])


def group(kind, *members):
    return {'kind': kind, 'members': set(members)}


class DeviceManagement(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(FIXTURE.read_text())
        verify(self.doc)
        self.groups = {('home', 'all-laptops'): group('device', 'laptop-1', 'kiosk-1'),
                       ('home', 'kiosks'): group('device', 'kiosk-1'),
                       ('home', 'contractors'): group('user', 'carol')}
        self.corp = lambda rule, device: device != 'personal-1'

    def test_same_policy_includes_one_device_and_excludes_another(self):
        a1 = self.doc['assignments'][0]
        self.assertTrue(targeted(self.doc, a1, 'laptop-1', None, self.groups, self.corp))
        self.assertFalse(targeted(self.doc, a1, 'kiosk-1', None, self.groups, self.corp))

    def test_filter_cannot_be_guessed(self):
        a1 = self.doc['assignments'][0]
        groups = self.groups | {('home', 'all-laptops'): group('device', 'laptop-1', 'personal-1')}
        self.assertFalse(targeted(self.doc, a1, 'personal-1', None, groups, self.corp))
        with self.assertRaises(NotEvaluable):
            targeted(self.doc, a1, 'laptop-1', None, groups)

    def test_exclusion_applies_only_within_group_kind(self):
        a2 = self.doc['assignments'][1]
        self.assertTrue(targeted(self.doc, a2, 'laptop-1', 'alice', self.groups))
        self.assertFalse(targeted(self.doc, a2, 'laptop-1', 'carol', self.groups))
        # A device-group exclusion does not remove an all-users inclusion.
        mixed = copy.deepcopy(a2)
        mixed['targets'][1]['group'] = {'mesh': 'home', 'id': 'kiosks'}
        self.assertTrue(targeted(self.doc, mixed, 'kiosk-1', 'alice', self.groups))

    def test_destructive_intent_requires_approval(self):
        for path in (('actions', 0), ('intents', 1, 'actions', 2)):
            doc = copy.deepcopy(self.doc)
            node = doc
            for key in path:
                node = node[key]
            del node['approval']
            with self.assertRaises(ValidationError):
                verify(doc)

    def test_setting_is_literal_or_vault_reference(self):
        doc = copy.deepcopy(self.doc)
        doc['intents'][0]['settings'][1]['value'] = 'plaintext'
        with self.assertRaises(ValidationError):
            verify(doc)

    def test_references_resolve(self):
        for mutate in (lambda d: d['assignments'][0]['intent'].update(revision='99'),
                       lambda d: d['assignments'][0]['targets'][0]['filter'].update(id='missing'),
                       lambda d: d['assignments'][1].update(deadlineAt=1)):
            doc = copy.deepcopy(self.doc)
            mutate(doc)
            with self.assertRaises(ValueError):
                verify(doc)

    def test_exclusion_target_cannot_carry_filter(self):
        doc = copy.deepcopy(self.doc)
        doc['assignments'][0]['targets'][1]['filter'] = {'id': 'corp-owned', 'mode': 'include'}
        with self.assertRaises(ValidationError):
            verify(doc)

    def test_conflict_names_the_other_intent(self):
        doc = copy.deepcopy(self.doc)
        del doc['status'][1]['conflictsWith']
        with self.assertRaises(ValidationError):
            verify(doc)


class IntuneImport(unittest.TestCase):
    rows = [
        {'id': 'x1', 'target': {'@odata.type': '#microsoft.graph.groupAssignmentTarget', 'groupId': 'laptops',
                                'deviceAndAppManagementAssignmentFilterId': 'corp',
                                'deviceAndAppManagementAssignmentFilterType': 'include'}},
        {'id': 'x2', 'target': {'@odata.type': '#microsoft.graph.exclusionGroupAssignmentTarget', 'groupId': 'kiosks'}},
        {'id': 'x3', 'target': {'@odata.type': '#microsoft.graph.allDevicesAssignmentTarget',
                                'deviceAndAppManagementAssignmentFilterType': 'none'}},
    ]

    def test_include_and_exclude_stay_distinct(self):
        _, edges, residuals = graph_page('intuneAssignments', self.rows, owner='bitlocker')
        self.assertEqual(residuals, [])
        self.assertEqual([(e['relation'], e['to'][2], e['assignment']) for e in edges], [
            ('assignment-include', 'laptops', {'mode': 'include', 'subject': 'group',
                                               'filter': {'id': 'corp', 'mode': 'include'}}),
            ('assignment-exclude', 'kiosks', {'mode': 'exclude', 'subject': 'group'}),
            ('assignment-include', 'all-devices', {'mode': 'include', 'subject': 'all-devices'})])

    def test_unknown_target_is_a_residual(self):
        rows = [{'id': 'x9', 'target': {'@odata.type': '#microsoft.graph.futureAssignmentTarget'}}]
        _, edges, residuals = graph_page('intuneAssignments', rows, owner='bitlocker')
        self.assertEqual(edges, [])
        self.assertEqual(residuals[0]['reason'], 'unrecognised-assignment-target')

    def test_encrypted_setting_is_reported(self):
        rows = [{'id': 'p1', 'omaSettings': [
            {'omaUri': './Vendor/MSFT/A', 'value': 'plain'},
            {'omaUri': './Vendor/MSFT/B', 'isEncrypted': True, 'secretReferenceValueId': 'ref', 'value': '****'}]}]
        _, _, residuals = graph_page('deviceConfigurations', rows)
        self.assertEqual(residuals, [dict(document='p', index=0, reason='non-exportable-secret',
                                          attribute='omaSettings/1/value')])
