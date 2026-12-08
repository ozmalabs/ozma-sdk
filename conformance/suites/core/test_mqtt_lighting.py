# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((ROOT / 'spec/contracts/mqtt-lighting-v1.schema.json').read_text())
VECTORS = json.loads((ROOT / 'conformance/golden/mqtt-lighting-draft.json').read_text())
PAYLOAD = {'request-in': 'command', 'command-out': 'command', 'ack-in': 'ack',
           'report-in': 'report', 'state-out': 'state', 'receipt-out': 'receipt'}


def activate(mapping):
    if not Draft202012Validator(SCHEMA).is_valid(mapping):
        return 'invalid-mapping'
    topics = [binding['topic'] for binding in mapping['bindings'].values()]
    if len(set(topics)) != len(topics):
        return 'topic-collision'
    if any(role.endswith('-in') and binding['endpointScope'] == mapping['bridgePublisherScope']
           for role, binding in mapping['bindings'].items()):
        return 'self-ingress'
    return 'active'


def valid(role, payload):
    schema = {'$defs': SCHEMA['$defs'], '$ref': f'#/$defs/{PAYLOAD[role]}'}
    return Draft202012Validator(schema).is_valid(payload)


class BridgeDouble:
    """Oracle for scripted events; scopes and policy decisions are test inputs."""

    def __init__(self, mapping, case):
        self.mapping = mapping
        self.bindings = {role: binding for role, binding in mapping['bindings'].items()
                         if role not in case.get('disable', [])}
        self.ingress = case.get('ingress', {})
        self.audiences = case.get('audiences', {})
        self.outputs = []
        self.inbound_ids = {}
        self.command_sequence = -1
        self.report_sequence = -1
        self.report_time = -1
        self.coverage_from = 0
        self.current_report = None
        self.occurrences = set()
        self.attempts = {}
        self.device_sequence = -1
        self.device_ids = set()

    def emit(self, role, payload):
        binding = self.bindings.get(role)
        if binding and self.audiences.get(role) == binding['endpointScope']:
            assert valid(role, payload)
            self.outputs.append(['publish', binding['topic'], False, payload])

    def receive(self, event, now):
        role = next((role for role, binding in self.bindings.items()
                     if binding['topic'] == event['topic'] and role.endswith('-in')), None)
        if role is None:
            return 'unmapped'
        binding = self.bindings[role]
        if any(event[key] != self.mapping[key]
               for key in ('mesh', 'mappingId', 'broker', 'account', 'tenant', 'revision')):
            return 'wrong-context'
        if (event['source'] == self.mapping['bridgePublisherScope']
                or event['source'] != binding['endpointScope'] or self.ingress.get(role) != event['source']):
            return 'unauthorized-source'
        payload = event['payload']
        if not valid(role, payload):
            return 'invalid-payload'
        if not event['retainQualified']:
            return 'unqualified-retain'
        if event['retain'] and role != 'report-in':
            return 'retained'
        if role == 'request-in':
            return self.request(payload, event, now)
        if role == 'report-in':
            return self.report(payload, event, now, binding['epoch'])
        return self.stage(payload['requestId'], 'device-acknowledged', now)

    def request(self, payload, event, now):
        issued, expiry = payload['issuedAtMs'], payload['expiresAtMs']
        if not (issued <= now < expiry and 0 < expiry - issued <= self.mapping['commandTtlMs']):
            return 'outside-window'
        request_id = payload['requestId']
        if request_id in self.inbound_ids:
            return 'duplicate' if self.inbound_ids[request_id] == payload else 'id-conflict'
        if payload['sequence'] <= self.command_sequence:
            return 'reordered'
        self.inbound_ids[request_id] = payload
        self.command_sequence = payload['sequence']
        self.outputs.append(['proposal', self.mapping['mesh'], self.mapping['target'],
                             event['source'], 'mqtt', payload])
        if event.get('ownerAllows') is True:
            self.outputs.append(['admitted', request_id, self.mapping['target'],
                                 payload['operation'], payload['on']])
            return 'admitted'
        return 'owner-denied'

    def report(self, payload, event, now, epoch):
        if payload['epoch'] != epoch:
            return 'wrong-epoch'
        sample = payload['observedAtMs']
        if sample > now or not event.get('sampleQualified'):
            return 'unqualified-sample'
        if (event['retain'] or self.coverage_from is None or sample < self.coverage_from
                or not self.fresh(sample, now)):
            self.outputs.append(['last-known', self.mapping['target'], event['source'], payload])
            return 'last-known'
        if payload['sequence'] <= self.report_sequence or sample < self.report_time:
            return 'nonadvancing-report'
        self.report_sequence, self.report_time = payload['sequence'], sample
        self.current_report = payload
        self.outputs.append(['observation', self.mapping['target'], event['source'], payload])
        attempt = self.attempts.get(payload.get('requestId'))
        if (attempt and attempt['issuedAtMs'] <= sample <= now < attempt['expiresAtMs']
                and attempt['on'] == payload['on'] and event.get('causeQualified')
                and not attempt['verified']):
            attempt['verified'] = True
            self.outputs.append(['effect-verified', payload['requestId']])
        return 'current'

    def fresh(self, sample, now):
        return 0 <= now - sample < self.mapping['reportMaxAgeMs']

    def lower(self, event, now):
        binding = self.bindings.get('command-out')
        if not binding:
            return 'unmapped'
        if event['origin'] != 'mesh-local':
            return 'nonlocal-origin'
        if not (event['admittedBy'] == self.mapping['owner'] and event['writer'] == self.mapping['bridgePeer']
                and event['target'] == self.mapping['target'] and event['revision'] == self.mapping['revision']
                and event['route'] == self.mapping['mappingId'] and event['actuatorQualified']
                and self.audiences.get('command-out') == binding['endpointScope']):
            return 'unauthorized-lowering'
        occurrence = event['occurrence']
        if occurrence in self.occurrences:
            return 'duplicate-occurrence'
        sequence = len(self.occurrences) + 1
        request_id = f'out-{sequence}'
        expiry = min(event['deadlineMs'], now + self.mapping['commandTtlMs'])
        payload = dict(requestId=request_id, sequence=sequence, on=event['on'],
                       operation=event['operation'], issuedAtMs=now, expiresAtMs=expiry)
        if not valid('command-out', payload):
            return 'invalid-payload'
        expiry_seconds = (expiry - now) // 1000
        if expiry_seconds < 1:
            return 'outside-window'
        self.occurrences.add(occurrence)
        self.attempts[request_id] = dict(payload, verified=False, stages=set())
        self.emit('command-out', payload)
        self.outputs.append(['message-expiry-seconds', request_id, expiry_seconds])
        return 'dispatched'

    def deliver(self, event, now):
        request_id = event['requestId']
        attempt = self.attempts[request_id]
        if event.get('retain') or now >= attempt['expiresAtMs']:
            return 'rejected-delivery'
        if request_id in self.device_ids or attempt['sequence'] <= self.device_sequence:
            return 'replayed-delivery'
        self.device_ids.add(request_id)
        self.device_sequence = attempt['sequence']
        self.outputs.append(['simulated-device-write', request_id, attempt['on']])
        return 'applied-by-double'

    def stage(self, request_id, stage, now):
        attempt = self.attempts.get(request_id)
        if not attempt or now >= attempt['expiresAtMs']:
            return 'unmatched-stage'
        if stage in attempt['stages']:
            return 'duplicate-stage'
        attempt['stages'].add(stage)
        self.outputs.append([stage, request_id])
        self.emit('receipt-out', dict(requestId=request_id, stage=stage))
        return stage

    def run(self, event):
        now = event['atMs']
        kind = event['event']
        if kind == 'mqtt':
            return self.receive(event, now)
        if kind == 'lower':
            return self.lower(event, now)
        if kind == 'deliver':
            return self.deliver(event, now)
        if kind == 'puback':
            return self.stage(event['requestId'], 'broker-accepted', now)
        if kind == 'local-report':
            if (event['origin'] != 'mesh-local' or not event['qualified']
                    or event['target'] != self.mapping['target']
                    or not self.fresh(event['observedAtMs'], now)):
                return 'unqualified-projection'
            self.emit('state-out', {'on': event['on']})
            return 'local-observation'
        if kind == 'gap':
            self.coverage_from = None
            self.current_report = None
            return 'coverage-gap'
        if kind == 'reconnect':
            self.coverage_from = now
            return 'coverage-resumed'
        if kind == 'view':
            if self.current_report and self.fresh(self.current_report['observedAtMs'], now):
                return 'on' if self.current_report['on'] else 'off'
            return 'stale'
        if kind == 'effect':
            attempt = self.attempts[event['requestId']]
            if attempt['verified']:
                return 'verified'
            return 'uncertain' if now >= attempt['expiresAtMs'] else 'unverified'
        raise AssertionError(f'Unknown event: {kind}')


class MqttLighting(unittest.TestCase):
    def test_activation(self):
        Draft202012Validator.check_schema(SCHEMA)
        for case in VECTORS['activation']:
            with self.subTest(case=case['name']):
                mapping = {**VECTORS['mapping'], **case.get('mapping', {})}
                self.assertEqual(activate(mapping), case['expected'])

    def test_scenarios(self):
        mapping = VECTORS['mapping']
        for case in VECTORS['scenarios']:
            with self.subTest(case=case['name']):
                for _ in range(2):
                    bridge = BridgeDouble(mapping, case)
                    for step in case['steps']:
                        event = {**VECTORS['defaults'].get(step['event'], {}), **step}
                        self.assertEqual(bridge.run(event), step['expected'], step)
                    self.assertEqual(bridge.outputs, case['outputs'])
