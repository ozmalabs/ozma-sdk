# SPDX-License-Identifier: MIT
"""Controller capability manifests and the capability wire.

Signatures are checked for shape and crypto policy. When the optional
`cryptography` package provides ML-DSA, they are also verified against the
test keys; otherwise any well-formed signature from a trusted key counts.
"""
import copy
import json
from pathlib import Path
import struct
import sys
import unittest

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import controller_capability as cc

GOLDEN = ROOT / 'conformance/golden'
MANIFESTS = json.loads((GOLDEN / 'controller-capability-v1.json').read_text())
WIRE = json.loads((GOLDEN / 'capability-wire-v1.json').read_text())
CORE = MANIFESTS['core']
POLICY = MANIFESTS['route_policy']
DOCS = MANIFESTS['manifests']
AUDIO = DOCS['audio']['manifest']


def parse(text):
    body = text.encode()
    env, _ = cc.read_frame(struct.pack('>I', len(body)) + body)
    return env


def run(test, fn, expect):
    """Call fn and compare its value, or the fault it raises, with expect."""
    try:
        got = fn()
    except cc.Fault as fault:
        got = fault.fault
    test.assertEqual(got, expect)


def patched(doc, patches):
    doc = copy.deepcopy(doc)
    for patch in patches:
        parent = doc
        for key in patch['path'][:-1]:
            parent = parent[key]
        last = patch['path'][-1]
        if patch.get('remove'):
            del parent[last]
        elif isinstance(parent, list) and last == len(parent):
            parent.append(patch['value'])
        else:
            parent[last] = patch['value']
    return doc


def frame_bytes(row):
    if 'body_hex' in row:
        body = bytes.fromhex(row['body_hex'])
    elif 'text' in row:
        body = row['text'].encode('utf-8')
        if 'pad' in row:
            pad = row['pad']
            env = json.loads(row['text'])
            parent = env
            for key in pad['path'][:-1]:
                parent = parent[key]
            if 'length' in pad:
                parent[pad['path'][-1]] = pad['char'] * pad['length']
            else:
                base = len(json.dumps(env, separators=(',', ':')).encode())
                parent[pad['path'][-1]] = 'x' * (pad['frame_bytes'] - base)
            body = json.dumps(env, separators=(',', ':')).encode()
            if 'frame_bytes' in pad:
                assert len(body) == pad['frame_bytes']
    else:
        body = b''
    prefix = bytes.fromhex(row['prefix_hex']) if 'prefix_hex' in row else struct.pack('>I', len(body))
    return prefix + body


def crypto_verify():
    try:
        from cryptography.hazmat.primitives.asymmetric import mldsa  # noqa: F401
    except ImportError:
        return cc.shape_verify
    return cc.crypto_verify


def classify(row):
    """Outcome of one frame vector: accept, discard, close or a fault value."""
    data = frame_bytes(row)
    try:
        if row['sender'] == 'core':
            env, rest = cc.read_frame(data)
            assert not rest
            if cc.check_envelope(env) == 'request':
                cc.check_request(env, 'core')
                cc.check_inbound(AUDIO, env)
            return 'accept', env
        connection = cc.Connection(WIRE['core']['contract'],
                                   {h: tuple(b) for h, b in WIRE['core']['handles'].items()},
                                   manifest=AUDIO)
        if row.get('state') != 'fresh':
            connection.bound = ('audio', 7)
        connection.outstanding.update(row.get('outstanding', {}))
        connection.streams.update(row.get('streams', {}))
        connection.unacked.update(row.get('unacked', {}))
        return connection.receive(data)
    except cc.Close:
        return 'close', None
    except cc.Discard:
        return 'discard', None
    except cc.Fault as fault:
        return fault.fault, None


class ControllerCapabilityManifest(unittest.TestCase):
    def test_schemas_and_registry(self):
        registry = json.loads((ROOT / 'spec/registry.json').read_text())
        documents = {row['id']: row.get('document') for row in registry['schemas']}
        for identifier, path in (('org.ozma.controller-capability/1', cc.MANIFEST_SCHEMA),
                                 ('org.ozma.capability-wire/1', cc.WIRE_SCHEMA)):
            self.assertEqual(ROOT / 'spec' / documents[identifier], path)
            Draft202012Validator.check_schema(json.loads(path.read_text()))

    def test_valid_set(self):
        self.assertEqual(cc.verify_set(list(DOCS.values()), CORE, POLICY), ['audio', 'example.terminal', 'media'])
        for doc in DOCS.values():
            cc.check_dispatch(doc, MANIFESTS['dispatch_document'])

    def test_signing_message(self):
        import hashlib
        doc = DOCS[MANIFESTS['signing']['manifest']]
        signature = doc['signatures'][MANIFESTS['signing']['signature']]
        message = cc.signing_message(doc, signature)
        self.assertEqual(hashlib.sha256(message).hexdigest(), MANIFESTS['signing']['message_sha256'])
        self.assertEqual(message[:64].hex(), MANIFESTS['signing']['message_prefix_hex'])
        # Key order in the manifest does not change the signed bytes.
        reordered = dict(doc, manifest=dict(reversed(list(doc['manifest'].items()))))
        self.assertEqual(cc.signing_message(reordered, signature), message)
        # The algorithm ID is part of the signed bytes.
        self.assertNotEqual(cc.signing_message(doc, dict(signature, algorithm='ml-dsa-87')), message)

    def test_policy_cases(self):
        verify = crypto_verify()
        trust_all = {k: (v['algorithm'], bytes.fromhex(v['public_key_hex'])) for k, v in MANIFESTS['trust'].items()}
        for case in MANIFESTS['policy_cases']:
            with self.subTest(case['name']):
                if case.get('requires_crypto') and verify is cc.shape_verify:
                    self.skipTest('needs cryptography with ML-DSA')
                doc = dict(DOCS['audio'], signatures=[MANIFESTS['signature_pool'][s] for s in case['signatures']])
                trust = {k: trust_all[k] for k in case.get('trust', trust_all)}
                policy = MANIFESTS['policies'][case['policy']]
                admit = lambda: cc.admit(doc, trust, policy, verify, MANIFESTS['algorithms'])
                if case['expected'] == 'accept':
                    self.assertTrue(admit())
                else:
                    with self.assertRaises(ValueError) as caught:
                        admit()
                    self.assertIn(case['reason'], str(caught.exception))

    def test_signatures_verify(self):
        verify = crypto_verify()
        if verify is cc.shape_verify:
            self.skipTest('cryptography with ML-DSA is not installed')
        trust = MANIFESTS['trust']
        signatures = [(DOCS[name], s) for name in DOCS for s in DOCS[name]['signatures']]
        signatures += [(DOCS['audio'], MANIFESTS['signature_pool'][label]) for label in trust]
        for doc, signature in signatures:
            with self.subTest(doc['manifest']['id'], key=signature['key_id']):
                key = bytes.fromhex(trust[signature['key_id']]['public_key_hex'])
                self.assertTrue(verify(doc, signature, key))
                changed = patched(doc, [{'path': ['manifest', 'version'], 'value': '9.9.9'}])
                self.assertFalse(verify(changed, signature, key))
                relabelled = dict(signature, key_id=signature['key_id'] + 'x')
                self.assertFalse(verify(doc, relabelled, key))

    def test_manifest_cases(self):
        for case in MANIFESTS['manifest_cases']:
            with self.subTest(case['name']):
                doc = patched(DOCS[case['manifest']], case['patch'])
                if case['expected'] == 'accept':
                    cc.verify_manifest(doc)
                elif case['reason'] == 'schema':
                    self.assertRaises(ValidationError, cc.verify_manifest, doc)
                else:
                    with self.assertRaises(ValueError) as caught:
                        cc.verify_manifest(doc)
                    self.assertNotIsInstance(caught.exception, ValidationError)
                    self.assertIn(case['reason'], str(caught.exception))

    def test_set_cases(self):
        for case in MANIFESTS['set_cases']:
            with self.subTest(case['name']):
                docs, core = copy.deepcopy(DOCS), CORE
                for patch in case['patch']:
                    if patch.get('core'):
                        core = patched(core, [patch])
                    else:
                        docs[patch['manifest']] = patched(docs[patch['manifest']], [patch])
                policy = case.get('route_policy', POLICY)
                if case['expected'] == 'accept':
                    cc.verify_set(list(docs.values()), core, policy)
                elif case['reason'] == 'schema':
                    self.assertRaises(ValidationError, cc.verify_set, list(docs.values()), core, policy)
                else:
                    with self.assertRaises(ValueError) as caught:
                        cc.verify_set(list(docs.values()), core, policy)
                    self.assertNotIsInstance(caught.exception, ValidationError)
                    self.assertIn(case['reason'], str(caught.exception))

    def test_update_cases(self):
        for case in MANIFESTS['update_cases']:
            with self.subTest(case['name']):
                new = patched(DOCS[case['manifest']], case['patch'])
                if case['expected'] == 'accept':
                    cc.check_update(list(DOCS.values()), new, CORE, POLICY)
                else:
                    with self.assertRaises(ValueError) as caught:
                        cc.check_update(list(DOCS.values()), new, CORE, POLICY)
                    self.assertIn(case['reason'], str(caught.exception))

    def test_dispatch_template_must_match(self):
        dispatch = copy.deepcopy(MANIFESTS['dispatch_document'])
        dispatch['templates'][0]['instanceKey'] = 'per-session'
        with self.assertRaisesRegex(ValueError, 'instance_key differs'):
            cc.check_dispatch(DOCS['audio'], dispatch)
        dispatch = copy.deepcopy(MANIFESTS['dispatch_document'])
        dispatch['templates'][0]['resources'].pop()
        with self.assertRaisesRegex(ValueError, 'differ from manifest lease requests'):
            cc.check_dispatch(DOCS['audio'], dispatch)
        with self.assertRaisesRegex(ValueError, 'not found'):
            cc.check_dispatch(patched(DOCS['audio'], [{'path': ['manifest', 'dispatch', 'template', 'revision'],
                                                       'value': '2'}]), MANIFESTS['dispatch_document'])

    def test_route_resolution(self):
        docs = list(DOCS.values())
        for row in MANIFESTS['routes']:
            with self.subTest(method=row['method'], path=row['path']):
                found = cc.resolve_route(docs, row['method'], row['path'], CORE)
                got = None if found is None else 'method' if found[1] is None else [found[0], found[1]['id']]
                self.assertEqual(got, row['expected'])
                if 'params' in row:
                    self.assertEqual(cc.match(found[1]['path'], row['path']), row['params'])
        # Without the core table only capability routes resolve.
        self.assertIsNone(cc.resolve_route(docs, 'GET', '/api/v1/users/me'))

    def test_route_precedence_is_total(self):
        # Templates of different shapes never tie, so a conflict is only a shared shape and method.
        paths = [r['path'] for d in DOCS.values() for r in d['manifest']['routes']]
        paths += [r['path'] for r in CORE['reserved_routes']]
        for a in paths:
            for b in paths:
                if cc.shape(a) != cc.shape(b) and cc.overlaps(a, b):
                    self.assertNotEqual(cc.precedence(a), cc.precedence(b), (a, b))

    def test_authorization(self):
        docs = list(DOCS.values())
        for case in MANIFESTS['authorization']['cases']:
            with self.subTest(case['name']):
                payload = {'route': case['route'], 'method': case['method'], 'path': case['path'], 'query': '',
                           'headers': [], 'timeout_ms': 30000, 'context': case['context']}
                env = {'protocol_version': 1, 'request_id': 'az-1', 'operation': 'http', 'payload': payload}
                self.assertEqual(cc.check_envelope(env), 'request')
                run(self, lambda: cc.authorize_http(docs, payload, CORE) and 'ok', case['expect'])
                owner = cc.resolve_route(docs, case['method'], case['path'])[0]
                run(self, lambda: cc.check_inbound(DOCS[owner]['manifest'], env) or 'ok', case['expect'])
                self.assertEqual(cc.needs_receipt(env, docs), case['receipt'])

    def test_scope_hierarchy(self):
        for granted, required, ok in ((['read'], 'read', True), (['write'], 'read', True),
                                      (['admin'], 'read', True), (['admin'], 'write', True),
                                      (['read'], 'write', False), (['read', 'write'], 'admin', False)):
            self.assertEqual(cc.satisfies(granted, required), ok, (granted, required))

    def test_deliveries(self):
        docs = list(DOCS.values())
        for case in MANIFESTS['deliveries']['cases']:
            with self.subTest(topic=case['topic'], major=case['major']):
                self.assertEqual(cc.subscribers(docs, case['topic'], case['major']), case['expect'])

    def test_core_rechecks_route_scope(self):
        docs = list(DOCS.values())
        payload = json.loads(next(r['text'] for r in WIRE['frames'] if r['name'] == 'forwarded http request'))['payload']
        self.assertEqual(cc.authorize_http(docs, payload)[0], 'audio')
        reader = copy.deepcopy(payload)
        reader['context']['scopes'] = ['read']
        with self.assertRaises(cc.Fault) as caught:
            cc.authorize_http(docs, reader)
        self.assertEqual(caught.exception.fault, 'denied')
        wrong = dict(payload, route='audio-read')
        with self.assertRaises(cc.Fault) as caught:
            cc.authorize_http(docs, wrong)
        self.assertEqual(caught.exception.fault, 'not_found')


class CapabilityWire(unittest.TestCase):
    def test_fault_mapping_is_total(self):
        self.assertEqual(WIRE['http_status'], cc.HTTP_STATUS)
        self.assertEqual(set(cc.HTTP_STATUS), set(cc.FAULTS))
        self.assertEqual(len(set(cc.HTTP_STATUS.values())), len(cc.FAULTS))
        for fault in cc.FAULTS:
            self.assertTrue(400 <= cc.http_status(fault) <= 599)

    def test_faults_are_the_broker_faults(self):
        self.assertEqual(cc.FAULTS, ('invalid_request', 'denied', 'unsupported', 'conflict', 'not_found',
                                     'resource_exhausted', 'unavailable', 'backend_unavailable', 'uncertain'))

    def test_frames(self):
        for row in WIRE['frames']:
            with self.subTest(row['name']):
                outcome, value = classify(row)
                self.assertEqual(outcome, row['expected'])
                if 'result' in row:
                    self.assertEqual(value, row['result'])

    def test_encode_refuses_oversized_frames(self):
        envelope = {'protocol_version': 1, 'request_id': 'r', 'operation': 'event',
                    'payload': {'topic': 'org.ozma.x', 'major': 1, 'data': {'pad': 'x' * cc.MAX_FRAME_BYTES}}}
        with self.assertRaises(cc.Fault) as caught:
            cc.encode_frame(envelope)
        self.assertEqual(caught.exception.fault, 'resource_exhausted')
        envelope['payload']['data']['pad'] = 'x'
        self.assertEqual(cc.read_frame(cc.encode_frame(envelope)), (envelope, b''))

    def test_receipts(self):
        docs = list(DOCS.values())
        receipts = cc.Receipts(WIRE['receipts']['ttl_ms'])
        executions = []

        def execute(env):
            executions.append(env['request_id'])
            return {'Ok': {'receipt': len(executions)}}

        for step in WIRE['receipts']['steps']:
            with self.subTest(step['name']):
                env, _ = cc.read_frame(struct.pack('>I', len(step['text'].encode())) + step['text'].encode())
                self.assertEqual(cc.check_envelope(env), 'request')
                before = len(executions)
                if cc.needs_receipt(env, docs):
                    result, executed = receipts.submit(env, step['at'], execute)
                else:
                    result, executed = execute(env), True
                self.assertEqual((result, executed), (step['result'], step['executed']))
                self.assertEqual(len(executions) - before, int(step['executed']))

    def test_canonical_numbers(self):
        # RFC 8785 number forms, which differ from Python's repr.
        for value, text in ((1e21, '1e+21'), (1e20, '100000000000000000000'), (1e-7, '1e-7'),
                            (0.000001, '0.000001'), (-0.5, '-0.5'), (0.0, '0'), (3, '3'), (1.5e300, '1.5e+300')):
            self.assertEqual(cc.canonical(value).decode(), text)
        self.assertEqual(cc.canonical({'b': 1, 'a': [True, None, 'é']}).decode(), '{"a":[true,null,"é"],"b":1}')

    def test_generation_fence(self):
        spec = WIRE['fence']
        fence = cc.Fence(spec['generation'])
        for step in spec['steps']:
            with self.subTest(step):
                if step['op'] == 'dispatch':
                    self.assertEqual(fence.dispatch(step['request_id']), step['expect'])
                elif step['op'] == 'swap' and step.get('expect') == 'reject':
                    self.assertRaises(ValueError, fence.swap, step['generation'], step['at'], spec['drain_timeout_ms'])
                elif step['op'] == 'swap':
                    fence.swap(step['generation'], step['at'], spec['drain_timeout_ms'])
                elif step['op'] == 'expire':
                    self.assertEqual(fence.expire(step['at']), step['expect'])
                else:
                    self.assertEqual(fence.reply(step['generation'], step['request_id'], step['at']), step['expect'])


    def test_draft_abi(self):
        self.assertEqual(cc.DRAFT_ABI, {'major': 1, 'minor': 0})
        self.assertEqual(cc.negotiate(WIRE['core']['contract'], cc.DRAFT_ABI), cc.DRAFT_ABI)

    def test_receipt_scopes(self):
        spec = WIRE['receipt_scopes']
        docs = list(DOCS.values())
        receipts = cc.Receipts(spec['ttl_ms'])
        executions = []

        def execute(env):
            executions.append(env['request_id'])
            return {'Ok': {'receipt': len(executions)}}

        for step in spec['steps']:
            with self.subTest(step['name']):
                env = parse(step['text'])
                self.assertEqual(cc.check_envelope(env), 'request')
                if cc.needs_receipt(env, docs):
                    scope = cc.receipt_scope(env, spec['instance'], step['connection'])
                    result, executed = receipts.submit(env, step['at'], execute, scope)
                else:
                    result, executed = execute(env), True
                self.assertEqual((result, executed), (step['result'], step['executed']))

    def _receipt_steps(self, spec):
        receipts = cc.Receipts(spec['ttl_ms'])
        requests = {name: parse(text) for name, text in spec['requests'].items()}
        for step in spec['steps']:
            with self.subTest(step['name']):
                env = requests[step['request']]
                if step['op'] == 'begin':
                    self.assertEqual(list(receipts.begin(env, step['at'])), step['expect'])
                elif step['op'] == 'commit':
                    receipts.commit(env, step['result'], step['at'])
                elif step['op'] == 'cancel':
                    receipts.cancel(env, step['at'], step['effect_started'])
                else:
                    self.assertEqual(cc.late(env, step['received_at'], step['at']), step['expect'])

    def test_deadlines(self):
        spec = WIRE['deadlines']
        self.assertEqual((cc.EVENT_TIMEOUT_MS, cc.REPLY_MARGIN_MS), (spec['event_timeout_ms'], spec['reply_margin_ms']))
        self._receipt_steps(spec)

    def test_streamed_receipts(self):
        spec = WIRE['streamed_receipts']
        self._receipt_steps(spec)
        streamed = [parse(t) for t in (spec['requests']['streamed'], spec['requests']['streamed-other-length'])]
        self.assertNotEqual(cc.request_digest(streamed[0]), cc.request_digest(streamed[1]))
        sink = cc.BodySink()
        late = spec['late_body']
        sink.open(late['stream'])
        sink.drop(late['stream'])
        for frame in late['frames']:
            with self.subTest(seq=frame['seq']):
                payload = dict({k: v for k, v in frame.items() if k != 'expect'}, stream=late['stream'])
                self.assertEqual(cc.check_envelope({
                    'protocol_version': 1, 'request_id': f's-{frame["seq"]}', 'operation': 'stream',
                    'payload': payload}), 'request')
                run(self, lambda: sink.receive(payload), frame['expect'])

    def test_lifecycle_order(self):
        spec = WIRE['lifecycle']
        machine = cc.Lifecycle(spec['generation'])
        for i, step in enumerate(spec['steps']):
            with self.subTest(i=i, step=step):
                if step['op'] == 'phase':
                    run(self, lambda: machine.apply(step['phase'], step['generation']) or 'ok', step['expect'])
                    if 'state' in step:
                        self.assertEqual(machine.state, step['state'])
                else:
                    run(self, lambda: machine.admit(step['operation']) or 'ok', step['expect'])

    def test_drain(self):
        spec = WIRE['drain']
        for row in spec['budgets']:
            self.assertEqual(cc.drain_budget_ms(row['drain_timeout_ms'], row['timeout_ms'], spec['reply_margin_ms']),
                             row['expect'])
        fence = cc.Fence(spec['fence']['generation'])
        for step in spec['fence']['steps']:
            with self.subTest(step):
                if step['op'] == 'dispatch':
                    self.assertEqual(fence.dispatch(step['request_id']), step['expect'])
                elif step['op'] == 'swap':
                    fence.swap(step['generation'], step['at'], spec['fence']['drain_timeout_ms'])
                elif step['op'] == 'drained':
                    self.assertEqual(fence.drained(), step['expect'])
                else:
                    self.assertEqual(fence.reply(step['generation'], step['request_id'], step['at']), step['expect'])

    def test_stream_acks(self):
        spec = WIRE['stream_acks']
        for row in spec['routes']:
            self.assertEqual(cc.stream_ack_timeout_ms(row['route']), row['expect'])
        sender = cc.StreamSender(spec['window'], spec['ack_timeout_ms'])
        for step in spec['steps']:
            with self.subTest(step):
                if step['op'] == 'send':
                    self.assertEqual(sender.send(step['chunk'], step['at']), step['expect'])
                elif step['op'] == 'ack':
                    sender.ack(step['seq'])
                else:
                    self.assertEqual(sender.check(step['at']), step['expect'])

    def test_websocket_messages(self):
        for row in WIRE['websocket']['messages']:
            self.assertEqual(cc.websocket_message(row['size']), row['expect'])
        self.assertFalse(cc.needs_receipt(parse(next(s['text'] for s in WIRE['receipt_scopes']['steps']
                                                     if 'websocket' in s['name'])), list(DOCS.values())))

    def test_body_limit(self):
        spec = WIRE['body_limit']
        route = next(r for r in AUDIO['routes'] if r['id'] == spec['route'])
        for row in spec['cases']:
            result = cc.body_limit(row['received_bytes'], route)
            self.assertEqual(result, row['expect'])
            if result is not None:
                cc.check_result('http', result, 'http')
        # 413 is an HTTP status in an Ok result; the fault table maps nothing to it.
        self.assertNotIn(413, cc.HTTP_STATUS.values())

    def test_handler_errors(self):
        for operation, result in WIRE['handler_errors'].items():
            self.assertEqual(cc.handler_error(operation), result)

    def test_on_behalf_of(self):
        spec = WIRE['on_behalf_of']
        for case in spec['cases']:
            with self.subTest(case['request_id']):
                run(self, lambda: cc.check_on_behalf_of(spec['inflight'], case['request_id'], spec['generation']),
                    case['expect'])

    def test_rpc_routing(self):
        spec = WIRE['rpc_routing']
        caller = DOCS[spec['caller']]['manifest']
        for case in spec['cases']:
            with self.subTest(case['name']):
                run(self, lambda: cc.route_rpc(caller, case['payload'], case['providers']), case['expect'])

    def test_revocation(self):
        host = cc.Host(WIRE['core']['contract'], {h: tuple(b) for h, b in WIRE['core']['handles'].items()},
                       manifest=AUDIO)
        connections = {}
        for step in WIRE['revocation']['steps']:
            with self.subTest(step=step):
                if step['op'] == 'connect':
                    connections[step['connection']] = host.connect()
                elif step['op'] == 'issue':
                    host.issue(step['handle'], step['capability'], step['generation'])
                elif step['op'] == 'unregister':
                    host.unregister(step['capability'], step['generation'])
                else:
                    body = step['text'].encode()
                    try:
                        outcome, value = connections[step['connection']].receive(struct.pack('>I', len(body)) + body)
                    except cc.Close:
                        outcome, value = 'close', None
                    except cc.Fault as fault:
                        outcome, value = fault.fault, None
                    self.assertEqual(outcome, step['expect'])
                    if 'generation' in step:
                        self.assertEqual(value['generation'], step['generation'])

    def test_launch_environment(self):
        spec = WIRE['launch']
        environ = dict(spec['environment'])
        self.assertEqual(cc.read_launch_environment(environ), (spec['expect']['socket'], spec['expect']['launch_handle']))
        self.assertEqual(environ, spec['expect']['remaining'])
        with self.assertRaises(cc.Fault) as caught:
            cc.read_launch_environment(dict(spec['missing']['environment']))
        self.assertEqual(caught.exception.fault, spec['missing']['expect'])


if __name__ == '__main__':
    unittest.main()
