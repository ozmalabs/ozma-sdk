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
        for reason, mutate in (
            ('unknown intent revision', lambda d: d['assignments'][0]['intent'].update(revision='99')),
            ('unknown filter', lambda d: d['assignments'][0]['targets'][0]['filter'].update(id='missing')),
            ('inverted window', lambda d: d['assignments'][1].update(deadlineAt=1)),
        ):
            doc = copy.deepcopy(self.doc)
            mutate(doc)
            with self.assertRaisesRegex(ValueError, reason):
                verify(doc)

    def test_exclusion_target_cannot_carry_filter(self):
        doc = copy.deepcopy(self.doc)
        doc['assignments'][0]['targets'][1]['filter'] = {'id': 'corp-owned', 'mode': 'include'}
        with self.assertRaises(ValidationError):
            verify(doc)

    def test_exclusion_is_decided_before_filters(self):
        a1 = self.doc['assignments'][0]
        # kiosk-1 is excluded, so the unevaluated filter cannot change the answer.
        self.assertFalse(targeted(self.doc, a1, 'kiosk-1', None, self.groups))

    def test_unevaluated_filter_matters_only_when_it_decides(self):
        a1 = copy.deepcopy(self.doc['assignments'][0])
        a1['targets'].append({'mode': 'include', 'subject': 'all-devices'})
        self.assertTrue(targeted(self.doc, a1, 'laptop-1', None, self.groups))

    def test_all_devices_with_device_group_exclusion(self):
        a = {'id': 'x', 'intent': {'id': 'bitlocker', 'revision': '3'}, 'targets': [
            {'mode': 'include', 'subject': 'all-devices'},
            {'mode': 'exclude', 'subject': 'group', 'group': {'mesh': 'home', 'id': 'kiosks'}}]}
        self.assertTrue(targeted(self.doc, a, 'laptop-1', None, self.groups))
        self.assertFalse(targeted(self.doc, a, 'kiosk-1', None, self.groups))

    def test_install_intent_belongs_to_app_assignments(self):
        doc = copy.deepcopy(self.doc)
        del doc['assignments'][1]['install']
        with self.assertRaisesRegex(ValueError, 'install intent is required for app intents only'):
            verify(doc)
        doc = copy.deepcopy(self.doc)
        doc['assignments'][0]['install'] = 'required'
        with self.assertRaisesRegex(ValueError, 'install intent is required for app intents only'):
            verify(doc)
        # One app, different intent per group: two assignments of the same revision.
        doc = copy.deepcopy(self.doc)
        doc['assignments'].append(dict(doc['assignments'][1], id='a3', install='uninstall'))
        verify(doc)

    def test_app_settings_belong_to_assignments(self):
        # Same app, device licensing for one group and user licensing for another.
        doc = copy.deepcopy(self.doc)
        licence = lambda on: [{'setting': 'iosVpp.useDeviceLicensing', 'value': on}]
        doc['assignments'][1]['appSettings'] = licence(True)
        doc['assignments'].append(dict(doc['assignments'][1], id='a4', appSettings=licence(False)))
        verify(doc)
        doc['assignments'][0]['appSettings'] = licence(True)
        with self.assertRaisesRegex(ValueError, 'app settings are only allowed for app intents'):
            verify(doc)
        doc = copy.deepcopy(self.doc)
        next(i for i in doc['intents'] if i['kind'] == 'app')['settings'] = licence(True)
        with self.assertRaises(ValidationError):
            verify(doc)

    def test_app_protection_state_comes_from_assignment_filters(self):
        doc = copy.deepcopy(self.doc)
        next(i for i in doc['intents'] if i['kind'] == 'app-protection')['enrollment'] = 'unmanaged-device'
        with self.assertRaises(ValidationError):
            verify(doc)
        # One policy, managed and unmanaged assignments with different filters.
        doc = copy.deepcopy(self.doc)
        mam = next(a for a in doc['assignments'] if a['intent']['id'] == 'mam')
        managed = copy.deepcopy(mam)
        managed.update(id='a-mam-managed')
        managed['targets'][0]['filter']['mode'] = 'exclude'
        doc['assignments'].append(managed)
        verify(doc)
        mam['targets'][0] = {'mode': 'include', 'subject': 'all-devices'}
        with self.assertRaisesRegex(ValueError, 'app protection targets users'):
            verify(doc)

    def test_rule_operands_match_operator(self):
        for rule in ({'setting': 'os.version', 'operator': 'eq'},
                     {'setting': 'disk', 'operator': 'present', 'value': 1}):
            doc = copy.deepcopy(self.doc)
            doc['intents'][1]['rules'][0] = rule
            with self.assertRaises(ValidationError):
                verify(doc)

    def test_schedule_fields_match_mode(self):
        for schedule in ({'mode': 'interval'}, {'mode': 'once', 'intervalMs': 5}, {'mode': 'daily'},
                         {'mode': 'once', 'useLocalTime': True}):
            doc = copy.deepcopy(self.doc)
            doc['intents'][4]['schedule'] = schedule
            with self.assertRaises(ValidationError):
                verify(doc)

    def test_status_and_filter_references(self):
        for reason, mutate in (
            ('unknown intent revision', lambda d: d['status'][0]['intent'].update(id='missing')),
            ('assignment of a different intent', lambda d: d['status'][0].update(assignment='a2')),
            ('filter platform does not match', lambda d: d['filters'][0].update(platform='macos')),
        ):
            doc = copy.deepcopy(self.doc)
            mutate(doc)
            with self.assertRaisesRegex(ValueError, reason):
                verify(doc)

    def test_native_remote_action_needs_name_and_approval(self):
        doc = copy.deepcopy(self.doc)
        doc['actions'][0].update(action='native', native='intune.windows-defender-update-signatures')
        verify(doc)
        for drop in ('native', 'approval'):
            broken = copy.deepcopy(doc)
            del broken['actions'][0][drop]
            with self.assertRaises(ValidationError):
                verify(broken)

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

    def test_unknown_or_incomplete_target_is_a_residual(self):
        cases = [
            ({'@odata.type': '#microsoft.graph.futureAssignmentTarget'}, 'unrecognised-assignment-target'),
            ({'@odata.type': '#microsoft.graph.configurationManagerCollectionAssignmentTarget',
              'collectionId': 'c1'}, 'unrecognised-assignment-target'),
            ({'@odata.type': '#microsoft.graph.groupAssignmentTarget', 'groupId': 'g',
              'deviceAndAppManagementAssignmentFilterType': 'include'}, 'unresolved-assignment-filter'),
            ({'@odata.type': '#microsoft.graph.groupAssignmentTarget'}, 'missing-assignment-group'),
        ]
        for target, reason in cases:
            with self.subTest(reason=reason):
                _, edges, residuals = graph_page('intuneAssignments', [{'id': 'x9', 'target': target}], owner='p')
                self.assertEqual(edges, [])
                self.assertEqual(residuals[0]['reason'], reason)
        _, edges, residuals = graph_page('intuneAssignments', self.rows[:1])
        self.assertEqual((edges, residuals[0]['reason']), ([], 'missing-assignment-owner'))

    def test_app_install_intent_is_kept(self):
        rows = [dict(self.rows[1], intent='uninstall'),
                {'id': 'x4', 'intent': 'availableWithoutEnrollment', 'target': self.rows[2]['target'],
                 'settings': {'@odata.type': '#microsoft.graph.win32LobAppAssignmentSettings',
                              'notifications': 'showReboot'}}]
        _, edges, residuals = graph_page('intuneAssignments', rows, owner='editor')
        self.assertEqual([e['assignment'].get('install') for e in edges], ['uninstall', 'available-without-enrollment'])
        self.assertEqual(residuals, [dict(document='p', index=1, reason='uninterpreted-assignment-settings',
                                          attribute='settings')])
        _, edges, residuals = graph_page('intuneAssignments', [dict(self.rows[1], intent='futureIntent')], owner='e')
        self.assertEqual((edges, residuals[0]['reason']), ([], 'unrecognised-install-intent'))

    def test_install_time_settings_are_projected(self):
        kind = '#microsoft.graph.win32LobAppAssignmentSettings'
        def project(**window):
            window.setdefault('@odata.type', '#microsoft.graph.mobileAppInstallTimeSettings')
            row = dict(self.rows[1], settings={'@odata.type': kind, 'installTimeSettings': window,
                                               'notifications': None})
            (edge,), residuals = graph_page('intuneAssignments', [row], owner='editor')[1:]
            return edge['assignment'], residuals
        # Wall-clock: the fields are kept as written, encoded as if UTC.
        detail, residuals = project(useLocalTime=True, startDateTime='2026-01-01T09:00:00Z',
                                    deadlineDateTime='2026-01-08T09:00:00.1230000+00:00')
        self.assertEqual(residuals, [])
        self.assertEqual({k: detail[k] for k in ('startAt', 'deadlineAt', 'useLocalTime', 'settingsType')},
                         {'startAt': 1767258000000, 'deadlineAt': 1767862800123, 'useLocalTime': True,
                          'settingsType': kind})
        # Instant: the offset is applied. 09:00+10:00 is 23:00 UTC the previous day.
        detail, residuals = project(useLocalTime=False, startDateTime='2026-01-01T09:00:00+10:00')
        self.assertEqual((detail['startAt'], residuals), (1767222000000, []))
        refused = {
            'wall clock with offset': dict(useLocalTime=True, startDateTime='2026-01-01T09:00:00+10:00'),
            'no offset': dict(useLocalTime=False, startDateTime='2026-01-01T09:00:00'),
            'before 1970': dict(useLocalTime=False, startDateTime='0001-01-01T00:00:00Z'),
            'sub-millisecond': dict(useLocalTime=False, startDateTime='2026-01-01T09:00:00.1234567Z'),
            'inverted window': dict(useLocalTime=False, startDateTime='2026-01-08T09:00:00Z',
                                    deadlineDateTime='2026-01-01T09:00:00Z'),
            'missing flag': dict(startDateTime='2026-01-01T09:00:00Z'),
            'unknown field': dict(useLocalTime=False, futureField=1),
            'unknown type': {'@odata.type': '#microsoft.graph.futureInstallTime', 'useLocalTime': False},
        }
        for name, window in refused.items():
            with self.subTest(name):
                detail, residuals = project(**window)
                self.assertEqual(residuals[0]['reason'], 'uninterpreted-assignment-settings')
                self.assertNotIn('startAt', detail)
        row = dict(self.rows[1], settings={'@odata.type': kind, 'restartSettings': {'gracePeriodInMinutes': 60}})
        (edge,), residuals = graph_page('intuneAssignments', [row], owner='e')[1:]
        self.assertEqual(residuals[0]['reason'], 'uninterpreted-assignment-settings')

    def test_encrypted_setting_is_reported(self):
        rows = [{'id': 'p1', 'omaSettings': [
            {'omaUri': './Vendor/MSFT/A', 'value': 'plain'},
            {'omaUri': './Vendor/MSFT/B', 'isEncrypted': True, 'secretReferenceValueId': 'ref', 'value': '****'}]}]
        _, _, residuals = graph_page('deviceConfigurations', rows)
        self.assertEqual(residuals, [dict(document='p', index=0, reason='non-exportable-secret',
                                          attribute='/omaSettings/1/value')])

    def test_settings_catalog_and_profile_secrets_are_reported(self):
        secret = {'@odata.type': '#microsoft.graph.deviceManagementConfigurationSecretSettingValue',
                  'value': 'tok', 'valueState': 'encryptedValueToken'}
        clear = dict(secret, valueState='notEncrypted')
        rows = [{'id': 'c1', 'settings': [{'settingInstance': {'simpleSettingValue': secret}},
                                          {'settingInstance': {'simpleSettingValue': clear}}]},
                {'id': 'w1', '@odata.type': '#microsoft.graph.windowsWifiConfiguration', 'preSharedKey': None},
                {'id': 'w2', '@odata.type': '#microsoft.graph.windowsWifiConfiguration', 'preSharedKey': '****'}]
        _, _, residuals = graph_page('configurationPolicies', rows)
        self.assertEqual([(r['index'], r['attribute']) for r in residuals],
                         [(0, '/settings/0/settingInstance/simpleSettingValue/value'), (2, '/preSharedKey')])
