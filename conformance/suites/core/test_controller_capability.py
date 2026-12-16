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
CRYPTO_VECTORS = json.loads((GOLDEN / 'crypto-policy-v1.json').read_text())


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


def trust_table(rows):
    """Trust store keyed by (algorithm, key_id); key_id is the label unless the row gives one."""
    return {(row['algorithm'], row.get('key_id', label)): bytes.fromhex(row['public_key_hex']) for label, row in rows.items()}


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
        trust_all = trust_table(MANIFESTS['trust'])
        for case in MANIFESTS['policy_cases']:
            with self.subTest(case['name']):
                if case.get('requires_crypto') and verify is cc.shape_verify:
                    self.skipTest('needs cryptography with ML-DSA')
                doc = dict(DOCS['audio'], signatures=[MANIFESTS['signature_pool'][s] for s in case['signatures']])
                trust = trust_table({k: MANIFESTS['trust'][k] for k in case.get('trust', MANIFESTS['trust'])})
                policy = MANIFESTS['policies'][case['policy']]
                now = case.get('now', MANIFESTS['policy_now'])
                evaluate = lambda: cc.evaluate_signatures(doc, trust, policy, verify, now)
                if case['expected'] == 'accept':
                    counted, ignored = evaluate()
                    self.assertTrue(counted)
                    if 'ignored' in case:
                        self.assertEqual({str(k): r for k, r in ignored.items()}, case['ignored'])
                else:
                    with self.assertRaises(ValueError) as caught:
                        evaluate()
                    self.assertIn(case['reason'], str(caught.exception))
                    if 'ignored' in case:
                        self.assertEqual({str(k): r for k, r in caught.exception.ignored.items()}, case['ignored'])
        self.assertEqual(trust_all, trust_table(MANIFESTS['trust']))

    def test_policies_are_crypto_policy_documents(self):
        a6 = {c['name']: c for c in CRYPTO_VECTORS['policy_documents']}
        for name, policy in MANIFESTS['policies'].items():
            with self.subTest(name):
                cc.load_policy(policy, MANIFESTS['policy_now'])
                if f'a4-{name}' in a6:
                    self.assertEqual(a6[f'a4-{name}']['policy'], policy)
        self.assertEqual(MANIFESTS['policies']['default'], cc.DEFAULT_POLICY)
        for bad, why in (({'allowed': ['ml-dsa-65-v1']}, 'alias'), ({'allowed': ['falcon-512']}, 'unregistered'),
                         ({'allowed': ['ml-dsa-65'], 'forbidden': ['ml-dsa-65']}, 'both allows and forbids'),
                         ({'allowed': ['ml-dsa-65'], 'rule': {'kind': 'threshold', 'count': 0}}, 'crypto policy'),
                         ({'allowed': ['ml-dsa-65'], 'rule': {'kind': 'all-of', 'algorithms': ['ed25519']}}, 'all-of'),
                         ({'allowed': ['ml-dsa-65'], 'rule': {'kind': 'hybrid-required'}}, 'hybrid-required'),
                         ({'allowed': ['ml-dsa-65'], 'domain': 'component-distribution'}, 'signing domain'),
                         ({'allowed': ['ml-dsa-65'], 'rule': {'kind': 'one-of'}}, 'crypto policy')):
            with self.subTest(bad=bad):
                with self.assertRaises(cc.PolicyError) as caught:
                    cc.load_policy(bad, MANIFESTS['policy_now'])
                self.assertIn(why, str(caught.exception))
        # Ed25519 is forbidden by the registry from 2036, so a policy allowing it no longer loads.
        with self.assertRaises(cc.PolicyError):
            cc.load_policy(MANIFESTS['policies']['hybrid-separate'], 2082758400)

    def test_registry_is_the_source_of_algorithms(self):
        registry = json.loads((ROOT / 'spec/crypto/algorithms-v1.json').read_text())
        sizes = {e['id']: e['sizes']['signature'] for e in registry['algorithms'] if e['purpose'] == 'signature'}
        # The algorithms section is a copy for earlier readers; it must agree with the registry.
        for algorithm, row in MANIFESTS['algorithms'].items():
            self.assertEqual(row['signature_bytes'], sizes[algorithm], algorithm)
        domain = next(d for d in registry['signing_domains'] if d['id'] == 'controller-capability')
        self.assertEqual(domain['formats'], [{'version': 1, 'framing': 'algorithm-id-v1',
                                              'domains': [cc.SIGNING_DOMAIN.decode()]}])
        for label, row in MANIFESTS['trust'].items():
            self.assertEqual(len(row['public_key_hex']) // 2, cc.ALGORITHMS[row['algorithm']]['sizes']['public_key'], label)

    def test_framing_agrees_with_the_crypto_suite(self):
        for case in CRYPTO_VECTORS['framing_cases']:
            with self.subTest(case['name']):
                if case['framing'] == 'algorithm-id-v1':
                    self.assertEqual(case['domain'].encode(), cc.SIGNING_DOMAIN)
                    doc = {'manifest': json.loads(case['payload'])}
                    self.assertEqual(cc.canonical(doc['manifest']), case['payload'].encode())
                    signature = {'algorithm': case['algorithm'], 'key_id': case['key_id']}
                    self.assertEqual(cc.signing_message(doc, signature).hex(), case['message'])
                elif case['framing'] == 'composite-v1':
                    self.assertEqual(cc.composite_message(case['algorithm'], case['payload'].encode()).hex(),
                                     case['message'])

    def test_composite_known_answer(self):
        if crypto_verify() is cc.shape_verify:
            self.skipTest('cryptography with ML-DSA is not installed')
        kat = json.loads((GOLDEN / 'crypto-kat-v1.json').read_text())
        for row in kat['ozma_composite']:
            key, message, signature = (bytes.fromhex(row[k]) for k in ('public_key', 'message', 'signature'))
            seed = bytes.fromhex(row['seed'])
            self.assertEqual(cc.public_key(row['algorithm'], [seed[:32], seed[32:]]), key)
            self.assertTrue(cc.verify_message(row['algorithm'], key, message, signature))
            # Each part signs the composite message, not M: lifted out, neither part verifies over M.
            self.assertFalse(cc.verify_message('ed25519', key[1952:], message, signature[3309:]))
            self.assertFalse(cc.verify_message('ml-dsa-65', key[:1952], message, signature[:3309]))
            framed = cc.composite_message(row['algorithm'], message)
            self.assertTrue(cc.verify_message('ed25519', key[1952:], framed, signature[3309:]))

    def test_canonical_json(self):
        for case in MANIFESTS['canonical_json']:
            with self.subTest(case['canonical']):
                self.assertEqual(cc.canonical(case['input']).decode(), case['canonical'])
        a6 = [c for c in CRYPTO_VECTORS['jcs_cases'] if 'canonical' in c]
        self.assertEqual(MANIFESTS['canonical_json'][:len(a6)], a6)

    def test_signatures_verify(self):
        verify = crypto_verify()
        if verify is cc.shape_verify:
            self.skipTest('cryptography with ML-DSA is not installed')
        trust = trust_table(MANIFESTS['trust'])
        pool = MANIFESTS['signature_pool']
        signatures = [(DOCS[name], s) for name in DOCS for s in DOCS[name]['signatures']]
        signatures += [(DOCS['audio'], pool[label]) for label in MANIFESTS['test_keys']]
        signatures += [(DOCS['audio'], pool['hybrid-1-ed25519-direct'])]
        for doc, signature in signatures:
            with self.subTest(doc['manifest']['id'], key=signature['key_id']):
                key = trust[(signature['algorithm'], signature['key_id'])]
                self.assertTrue(verify(doc, signature, key))
                changed = patched(doc, [{'path': ['manifest', 'version'], 'value': '9.9.9'}])
                self.assertFalse(verify(changed, signature, key))
                relabelled = dict(signature, key_id=signature['key_id'] + 'x')
                self.assertFalse(verify(doc, relabelled, key))
        for label in ('hybrid-1-stripped', 'classic-key-as-pq', 'pq-2026-as-pq-2025'):
            signature = pool[label]
            key = trust.get((signature['algorithm'], signature['key_id']))
            self.assertFalse(key is not None and verify(DOCS['audio'], signature, key), label)
        for name, row in MANIFESTS['test_keys'].items():
            self.assertEqual(cc.public_key(row['algorithm'], [bytes.fromhex(s) for s in row['seeds_hex']]).hex(),
                             MANIFESTS['trust'][name]['public_key_hex'])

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
                    routes = {r['id']: r for d in docs.values() for r in d['manifest']['routes']}
                    for route_id, kind in case.get('route_classes', {}).items():
                        self.assertEqual(cc.route_class(routes[route_id]), kind)
                    for route_id, receipt in case.get('receipts', {}).items():
                        self.assertEqual(cc.route_needs_receipt(routes[route_id]), receipt)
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
                manifest = DOCS[case['capability']]['manifest']
                run(self, lambda: cc.check_inbound(manifest, env) or 'ok', case['expect'])
                self.assertEqual(cc.needs_receipt(env, docs), case['receipt'])
                if case['expect'] == 'ok':
                    self.assertEqual(cc.needs_receipt_for(env, manifest), case['receipt'])

    def test_scope_hierarchy(self):
        for granted, required, ok in ((['read'], 'read', True), (['write'], 'read', True),
                                      (['admin'], 'read', True), (['admin'], 'write', True),
                                      (['read'], 'write', False), (['read', 'write'], 'admin', False)):
            self.assertEqual(cc.satisfies(granted, required), ok, (granted, required))
        # Scope values are exactly read, write and admin; others are refused, not ignored.
        for granted, required in ((['owner'], 'read'), (['read'], 'owner'), (['read', 'Read'], 'read')):
            self.assertRaises(ValueError, cc.satisfies, granted, required)
        scopes = cc._wire['$defs']['scopes']['items']['enum']
        self.assertEqual(scopes, list(cc.SCOPE_RANK))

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
                if 'capability' in step:
                    self.assertEqual(cc.needs_receipt_for(env, DOCS[step['capability']]['manifest']),
                                     cc.needs_receipt(env, docs))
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
        self.assertEqual(cc.ABI, WIRE['revision_9']['core']['contract'])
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
                if 'capability' in step:
                    self.assertEqual(cc.needs_receipt_for(env, DOCS[step['capability']]['manifest']),
                                     cc.needs_receipt(env, docs))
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

    def test_body_close(self):
        spec = WIRE['body_close']
        for case in spec['cases']:
            with self.subTest(case):
                self.assertEqual(cc.request_body_end(case['close_code'], case['received_bytes'], case['declared_bytes']),
                                 case['expect'])
        self.assertEqual(cc.ABORTED_BODY_RESULT, spec['aborted_result'])
        self.assertTrue(cc.needs_receipt_for(parse(spec['requests']['upload']), AUDIO))
        self._receipt_steps(spec)

    def test_late_work(self):
        spec = WIRE['late_work']
        for check in spec['checks']:
            with self.subTest(check):
                env = parse(spec['requests'][check['request']])
                self.assertEqual(cc.late_work(env, check['received_at'], check['at'],
                                              check.get('drain_timeout_ms', spec['drain_timeout_ms'])), check['expect'])
        self.assertEqual(AUDIO['lifecycle']['drain_timeout_ms'], spec['drain_timeout_ms'])
        self._receipt_steps(spec)

    def test_inbound_order(self):
        spec = WIRE['inbound_order']
        manifest = DOCS[spec['capability']]['manifest']
        receipts = cc.Receipts(spec['ttl_ms'])
        lifecycle = cc.Lifecycle(spec['generation'])
        for step in spec['steps']:
            with self.subTest(step['name']):
                env = parse(step['text'])
                self.assertEqual(cc.check_envelope(env), 'request')
                lifecycle.state = step['state']
                outcome, value = cc.receive_inbound(manifest, env, lifecycle, receipts, step['at'])
                self.assertEqual(value if outcome == 'answer' else outcome, step['expect'])
                if 'commit' in step:
                    receipts.commit(env, step['commit'], step['at'])

    def test_effect_signal(self):
        for case in WIRE['effect_signal']['cases']:
            with self.subTest(case['calls']):
                signal, refused = cc.EffectSignal(), None
                for call in case['calls']:
                    try:
                        getattr(signal, call)()
                    except ValueError:
                        refused = call
                self.assertEqual(signal.started, case['started'])
                self.assertEqual(refused, case.get('refused'))

    def test_publish_checks_schema_before_declaration(self):
        # A wildcard topic that is also undeclared: the schema answer comes first.
        text = ('{"protocol_version":1,"request_id":"ev-pub-9","operation":"event","payload":'
                '{"topic":"org.ozma.undeclared.*","major":1,"data":{}}}')
        outcome, _ = classify({'name': 'wildcard publish', 'sender': 'capability', 'text': text})
        self.assertEqual(outcome, 'invalid_request')
        text = text.replace('.*', '.thing')
        outcome, _ = classify({'name': 'undeclared publish', 'sender': 'capability', 'text': text})
        self.assertEqual(outcome, 'denied')

    def test_launch_environment(self):
        spec = WIRE['launch']
        environ = dict(spec['environment'])
        self.assertEqual(cc.read_launch_environment(environ), (spec['expect']['socket'], spec['expect']['launch_handle']))
        self.assertEqual(environ, spec['expect']['remaining'])
        with self.assertRaises(cc.Fault) as caught:
            cc.read_launch_environment(dict(spec['missing']['environment']))
        self.assertEqual(caught.exception.fault, spec['missing']['expect'])


R4M = MANIFESTS['revision_4']
R4W = WIRE['revision_4']
EDGE_DOC = MANIFESTS['manifests_r4']['example.edge']
EDGE = EDGE_DOC['manifest']
R4_DOCS = dict(DOCS, **{'example.edge': EDGE_DOC})
BY_NAME = {name: doc['manifest'] for name, doc in R4_DOCS.items()}


def classify_r4(row):
    """Outcome of a revision 4 frame vector on a connection that negotiated row['minor']."""
    data = frame_bytes(row)
    try:
        if row['sender'] == 'core':
            env, rest = cc.read_frame(data)
            assert not rest
            if cc.check_envelope(env) == 'request':
                cc.check_request(env, 'core')
                cc.check_inbound(BY_NAME[row['manifest']], env, row['minor'])
            return 'accept', env
        connection = cc.Connection(WIRE['core']['contract'],
                                   {h: tuple(b) for h, b in WIRE['core']['handles'].items()},
                                   manifest=BY_NAME[row['manifest']])
        connection.bound, connection.minor = ('audio', 7), row['minor']
        connection.outstanding.update(row.get('outstanding', {}))
        connection.streams.update(row.get('streams', {}))
        connection.stream_kinds.update(row.get('stream_kinds', {}))
        return connection.receive(data)
    except cc.Close:
        return 'close', None
    except cc.Discard:
        return 'discard', None
    except cc.Fault as fault:
        return fault.fault, None


class Revision4Manifest(unittest.TestCase):
    def test_example_manifest_signatures(self):
        verify = crypto_verify()
        if verify is cc.shape_verify:
            self.skipTest('cryptography with ML-DSA is not installed')
        trust = trust_table(MANIFESTS['trust'])
        self.assertEqual([s['algorithm'] for s in EDGE_DOC['signatures']], ['ml-dsa-65', 'ml-dsa-65+ed25519'])
        for signature in EDGE_DOC['signatures']:
            key = trust[(signature['algorithm'], signature['key_id'])]
            self.assertTrue(verify(EDGE_DOC, signature, key))
            self.assertFalse(verify(patched(EDGE_DOC, [{'path': ['manifest', 'routes', 3, 'principals'],
                                                        'value': ['user']}]), signature, key))
        self.assertEqual(cc.admit(EDGE_DOC, trust, verify=verify), [EDGE_DOC['signatures'][0]])
        counted, _ = cc.evaluate_signatures(EDGE_DOC, trust, MANIFESTS['policies']['hybrid-composite'], verify)
        self.assertEqual(counted, [EDGE_DOC['signatures'][1]])

    def test_abi(self):
        self.assertEqual(cc.ABI_1_1, {'major': 1, 'minor': 1})
        self.assertEqual(EDGE['contract'], cc.ABI_1_1)
        self.assertEqual(cc.negotiate(cc.ABI, cc.DRAFT_ABI), cc.DRAFT_ABI)
        self.assertEqual(cc.abi_manifest_features(DOCS['audio']['manifest']), [])
        self.assertTrue(cc.abi_manifest_features(EDGE))

    def test_manifest_cases(self):
        for case in R4M['manifest_cases']:
            with self.subTest(case['name']):
                doc = patched(R4_DOCS[case['manifest']], case['patch'])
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
        for case in R4M['set_cases']:
            with self.subTest(case['name']):
                docs, core = copy.deepcopy(R4_DOCS), R4M['core']
                for patch in case['patch']:
                    if patch.get('core'):
                        core = patched(core, [patch])
                    else:
                        docs[patch['manifest']] = patched(docs[patch['manifest']], [patch])
                policy = case.get('route_policy', R4M['route_policy'])
                if case['expected'] == 'accept':
                    order = cc.verify_set(list(docs.values()), core, policy)
                    self.assertEqual(sorted(order), sorted(docs))
                    routes = {r['id']: r for r in docs['example.edge']['manifest']['routes']}
                    for route_id, kind in case.get('route_classes', {}).items():
                        self.assertEqual(cc.route_class(routes[route_id]), kind)
                    for route_id, receipt in case.get('receipts', {}).items():
                        self.assertEqual(cc.route_needs_receipt(routes[route_id]), receipt)
                else:
                    with self.assertRaises(ValueError) as caught:
                        cc.verify_set(list(docs.values()), core, policy)
                    self.assertNotIsInstance(caught.exception, ValidationError)
                    self.assertIn(case['reason'], str(caught.exception))

    def test_routes(self):
        docs = list(R4_DOCS.values())
        for row in R4M['routes']:
            with self.subTest(method=row['method'], path=row['path'], upgrade=row.get('upgrade')):
                found = cc.resolve_route(docs, row['method'], row['path'], R4M['core'], row.get('upgrade', False))
                got = None if found is None else 'method' if found[1] is None else [found[0], found[1]['id']]
                self.assertEqual(got, row['expected'])
                if 'params' in row:
                    self.assertEqual(cc.match(found[1]['path'], row['path']), row['params'])
        paths = [r['path'] for d in docs for r in d['manifest']['routes']] + [r['path'] for r in CORE['reserved_routes']]
        for a in paths:
            for b in paths:
                if cc.shape(a) != cc.shape(b) and cc.overlaps(a, b):
                    self.assertNotEqual(cc.precedence(a), cc.precedence(b), (a, b))

    def test_authorization(self):
        docs = list(R4_DOCS.values())
        for case in R4M['authorization']:
            with self.subTest(case['name']):
                payload = {'route': case['route'], 'method': case['method'], 'path': case['path'], 'query': '',
                           'headers': [], 'timeout_ms': 30000, 'context': case['context']}
                env = {'protocol_version': 1, 'request_id': 'az-1', 'operation': 'http', 'payload': payload}
                if case['expect'] != 'invalid_request' or 'auth_method' not in case['context']:
                    self.assertEqual(cc.check_envelope(env), 'request')
                run(self, lambda: cc.authorize_http(docs, payload, R4M['core']) and 'ok', case['expect'])
                run(self, lambda: cc.check_inbound(BY_NAME[case['capability']], env, 1) or 'ok', case['expect'])
                self.assertEqual(cc.needs_receipt(env, docs), case['receipt'])

    def test_hosts(self):
        claims = [tuple(row) for row in R4M['hosts']['claims']]
        for case in R4M['hosts']['cases']:
            with self.subTest(case['host']):
                found = cc.resolve_host(claims, case['host'])
                self.assertEqual(None if found is None else [found[0], found[1]['id']], case['expect'])

    def test_verifier_only(self):
        verify = crypto_verify()
        trust = trust_table(MANIFESTS['trust'])
        for case in R4M['verifier_only']['cases']:
            with self.subTest(case['name']):
                doc = dict(DOCS['audio'], signatures=[MANIFESTS['signature_pool'][s] for s in case['signatures']])
                for expect, check in ((case['stateless'], lambda: cc.verify_manifest(doc)),
                                      (case['verifier'], lambda: cc.evaluate_signatures(
                                          doc, trust, MANIFESTS['policies'][case['policy']], verify, case['now']))):
                    if expect == 'accept':
                        check()
                    else:
                        with self.assertRaises(ValueError) as caught:
                            check()
                        self.assertIn(expect, str(caught.exception))

    def test_update_plans(self):
        for case in R4M['update_plans']['cases']:
            with self.subTest(case):
                doc = patched(R4_DOCS[case['manifest']], case['patch'])
                cc.verify_manifest(doc)
                self.assertEqual(cc.update_plan(doc['manifest'])[0], case['expect'])


class Revision4Wire(unittest.TestCase):
    def test_frames(self):
        for row in R4W['frames']:
            with self.subTest(row['name']):
                outcome, value = classify_r4(row)
                self.assertEqual(outcome, row['expected'])

    def test_abi_gating_is_total(self):
        # Every 1.1 frame vector that is accepted at minor 1 names a field abi_features knows.
        for row in R4W['frames']:
            if row['sender'] == 'core' and row['minor'] == 0 and row['expected'] == 'invalid_request':
                env = parse(row['text'])
                if cc.abi_features(env):
                    run(self, lambda: cc.check_abi(env, 0), 'invalid_request')
                    self.assertIsNone(cc.check_abi(env, 1))

    def test_readmit(self):
        spec = R4W['readmit']
        host = cc.Host(WIRE['core']['contract'], {h: tuple(b) for h, b in WIRE['core']['handles'].items()},
                       manifest=AUDIO)
        connections = {}
        for i, step in enumerate(spec['steps']):
            with self.subTest(i=i, step=step['op']):
                if step['op'] == 'connect':
                    connections[step['connection']] = host.connect()
                elif step['op'] == 'register':
                    host.register(step['capability'], step['generation'])
                elif step['op'] == 'restart':
                    host.restart(step['receipts_persisted'])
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
                    if 'result' in step:
                        self.assertEqual(value, step['result'])
                        cc._results['helloResult'].validate(value)
        machine = cc.Lifecycle(7)
        for i, step in enumerate(spec['lifecycle']):
            with self.subTest(lifecycle=i):
                if step['op'] == 'request':
                    run(self, lambda: machine.admit(step['operation']) or 'ok', step['expect'])
                elif step['phase'] == 'readmit':
                    run(self, lambda: machine.readmit() or 'ok', step['expect'])
                else:
                    run(self, lambda: machine.apply(step['phase'], 7) or 'ok', step['expect'])
                if 'state' in step:
                    self.assertEqual(machine.state, step['state'])
        CapabilityWire._receipt_steps(self, spec['receipts'])

    def test_liveness(self):
        spec = R4W['liveness']
        self.assertEqual((cc.PING_MISSES, cc.PING_INTERVAL_MS, cc.PING_TIMEOUT_MS), (spec['misses'], 10000, 5000))
        for probe in spec['probes']:
            self.assertEqual(cc.Liveness(probe['minor'], spec['interval_ms'], spec['timeout_ms']).send(0), probe['expect'])
        live = cc.Liveness(1, spec['interval_ms'], spec['timeout_ms'])
        for step in spec['steps']:
            with self.subTest(step):
                if step['op'] == 'send':
                    live.send(step['at'])
                elif step['op'] == 'reply':
                    live.reply(step['at'])
                else:
                    self.assertEqual(live.check(step['at']), step['expect'])
        ping = parse(spec['request'])
        self.assertFalse(cc.needs_receipt(ping, []))
        for row in spec['phases']:
            machine = cc.Lifecycle(7)
            machine.state = row['state']
            run(self, lambda: machine.apply('ping', 7) or 'ok', row['expect'])
            if row['expect'] == 'ok':
                self.assertEqual(machine.state, row['state'])

    def test_exchange_call(self):
        for case in R4W['exchange_call']['cases']:
            with self.subTest(case['name']):
                run(self, lambda: cc.exchange_call(case['exchange']), case['expect'])

    def test_websocket_authority(self):
        authority = cc.WebSocketAuthority()
        for i, step in enumerate(R4W['websocket_authority']['steps']):
            with self.subTest(i=i):
                if step['op'] == 'upgrade':
                    authority.upgrade(step['stream'], step['authority'])
                elif step['op'] == 'arrive':
                    authority.arrive(step['stream'], step['chunk'])
                elif step['op'] == 'end':
                    authority.end(step['stream'])
                else:
                    run(self, lambda: authority.name(step['stream']), step['expect'])

    def test_late(self):
        spec = R4W['late']
        for check in spec['streams']:
            with self.subTest(check):
                env = parse(spec['requests'][check['request']])
                self.assertEqual(cc.response_stream(env, check['received_at'], check['at'], check['drain_timeout_ms'],
                                                    check['kind']), check['expect'])
        receipts = cc.Receipts(spec['ttl_ms'])
        for step in spec['steps']:
            with self.subTest(step['name']):
                env = parse(spec['requests'][step['request']])
                if step['op'] == 'begin':
                    self.assertEqual(list(receipts.begin(env, step['at'])), step['expect'])
                elif step['op'] == 'cancel':
                    receipts.cancel(env, step['at'], step['effect_started'])
                else:
                    self.assertEqual(receipts.finish(env, step['result'], step['at']), step['expect'])
        for case in spec['effect_signal']:
            with self.subTest(case['calls']):
                signal, refused = cc.EffectSignal(), None
                for call in case['calls']:
                    try:
                        getattr(signal, call)()
                    except ValueError:
                        refused = call
                self.assertEqual((signal.started, refused), (case['started'], case.get('refused')))

    def test_streamed_rpc(self):
        spec = R4W['streamed_rpc']
        caller = DOCS[spec['caller']]['manifest']
        for case in spec['cases']:
            with self.subTest(case['name']):
                run(self, lambda: cc.route_rpc(caller, case['payload'], case['providers']), case['expect'])
                if 'forwarded' in case:
                    minor = next(iter(case['providers'].values()))['minor']
                    self.assertEqual(cc.forwarded_rpc(case['payload'], minor), case['forwarded'])
        for case in spec['body_close']:
            self.assertEqual(cc.request_body_end(case['close_code']), case['expect'])
        CapabilityWire._receipt_steps(self, spec['receipts'])

    def test_fragments(self):
        spec = R4W['fragments']
        for row in spec['messages']:
            with self.subTest(row):
                self.assertEqual(cc.websocket_message(row['size'], row['max_message_bytes'], row['minor']), row['expect'])
        assembler = cc.MessageAssembler(spec['max_message_bytes'])
        for i, step in enumerate(spec['steps']):
            with self.subTest(i=i):
                run(self, lambda: assembler.feed(step['chunk'], step.get('size', 0), step.get('continues', False)),
                    step['expect'])

    def test_edge(self):
        spec = R4W['edge']
        self.assertEqual(cc.edge_request_headers(spec['request_headers']['in']), spec['request_headers']['expect'])
        routes = {r['id']: r for r in EDGE['routes']}
        for row in spec['queries']:
            self.assertEqual(cc.edge_query(row['query'], routes[row['route']]), row['expect'], row)
        for row in spec['bodies']:
            self.assertEqual(cc.edge_request_body(row['headers'], routes[row['route']]), row['expect'], row)
        for row in spec['responses']:
            self.assertEqual(cc.edge_response_headers(row['capability'], row['route'], row['headers'],
                                                      spec['response_policy']), row['expect'], row['route'])
        for row in spec['browser_session']:
            self.assertEqual(cc.browser_session_origin(row['method'], row['headers'], spec['origin']), row['expect'], row)
        docs = list(R4_DOCS.values())
        for row in spec['head']:
            with self.subTest(head=row['path']):
                found = cc.edge_method(docs, row['method'], row['path'], CORE)
                got = None if found is None else 'method' if found[1] is None else [found[0], found[1]['id'], found[2]]
                self.assertEqual(got, row['expect'])
        for row in spec['preflight']:
            with self.subTest(preflight=row['headers']):
                self.assertEqual(list(cc.edge_preflight(docs, row['path'], row['headers'], spec['cors'], CORE)),
                                 row['expect'])
        for row in spec['cors_responses']:
            self.assertEqual(cc.edge_cors_headers(row['request'], row['response'], spec['cors']), row['expect'])
        profiles = spec['error_profiles']
        for row in profiles['scopes']:
            for profile in cc.ERROR_PROFILES:
                self.assertEqual(cc.edge_scope_allows(profile, row['granted'], row['required']), row[profile], row)
                # The legacy rule never allows more than the hierarchy the capability rechecks.
                if cc.edge_scope_allows('legacy', row['granted'], row['required']):
                    self.assertTrue(cc.satisfies(row['granted'], row['required']))
        for row in profiles['bodies']:
            for profile in cc.ERROR_PROFILES:
                self.assertEqual(cc.edge_error(profile, row['status'], row.get('scope')), row[profile], row)

    def test_lease_grants(self):
        spec = R4W['lease_grants']
        manifest = BY_NAME[spec['manifest']]
        for case in spec['cases']:
            with self.subTest(case['name']):
                env = {'protocol_version': 1, 'request_id': 'life-1', 'operation': 'lifecycle',
                       'payload': {'phase': 'register', 'generation': 7, 'timeout_ms': 5000, 'leases': case['leases']}}
                self.assertEqual(cc.check_envelope(env), 'request')
                run(self, lambda: cc.check_lease_grants(manifest, case['leases']) or 'ok', case['expect'])

    def test_lease_epochs(self):
        table = cc.LeaseTable()
        for i, step in enumerate(R4W['lease_epochs']['steps']):
            with self.subTest(i=i, step=step):
                if step['op'] == 'grant':
                    run(self, lambda: table.grant(step['resource'], step['holder'], step.get('overlap', 'forbid')),
                        step['expect'])
                elif step['op'] == 'release':
                    table.release(step['resource'], step['holder'])
                elif step['op'] == 'fence':
                    table.fence(step['resource'])
                else:
                    run(self, lambda: table.write(step['resource'], step['holder'], step['epoch']), step['expect'])

    def test_json_fidelity(self):
        spec = R4W['json_fidelity']
        for text in spec['values']:
            self.assertEqual(cc.wire_json(text), text)
        for row in spec['canonical']:
            self.assertEqual(cc.canonical(json.loads(row['input'])).decode(), row['canonical'])
        for text in spec['rejected']:
            self.assertRaises(cc.Close, cc.wire_json, text)


R5M = MANIFESTS['revision_5']
R5W = WIRE['revision_5']
CRED_DOC = MANIFESTS['manifests_r5']['example.credential']
CRED = CRED_DOC['manifest']
R5_DOCS = dict(R4_DOCS, **{'example.credential': CRED_DOC})
BY_NAME.update({'example.credential': CRED})


def r5_env(name):
    return parse(R5W['digest']['requests'][name])


class Revision5Manifest(unittest.TestCase):
    def test_example_manifest_signature(self):
        verify = crypto_verify()
        if verify is cc.shape_verify:
            self.skipTest('cryptography with ML-DSA is not installed')
        trust = trust_table(MANIFESTS['trust'])
        [signature] = CRED_DOC['signatures']
        self.assertEqual((signature['algorithm'], signature['key_id']), ('ml-dsa-65', 'pq-2025'))
        key = trust[(signature['algorithm'], signature['key_id'])]
        self.assertTrue(verify(CRED_DOC, signature, key))
        tampered = patched(CRED_DOC, [{'path': ['manifest', 'routes', 0, 'credential', 'kind'], 'value': 'share_grant'}])
        self.assertFalse(verify(tampered, signature, key))
        self.assertEqual(cc.admit(CRED_DOC, trust, verify=verify), [signature])
        # Signing keeps RFC 8785: every earlier manifest verifies byte for byte.
        for name, doc in list(DOCS.items()) + list(MANIFESTS['manifests_r4'].items()):
            for sig in doc['signatures']:
                if (sig['algorithm'], sig['key_id']) in trust:
                    self.assertTrue(verify(doc, sig, trust[(sig['algorithm'], sig['key_id'])]), name)

    def test_abi(self):
        self.assertEqual(cc.ABI_1_2, {'major': 1, 'minor': 2})
        self.assertEqual(CRED['contract'], cc.ABI_1_2)
        self.assertEqual(cc.abi12_manifest_features(EDGE), [])
        self.assertTrue(cc.abi12_manifest_features(CRED))
        self.assertEqual(cc.negotiate(cc.ABI, cc.ABI_1_1), cc.ABI_1_1)

    def test_manifest_cases(self):
        for case in R5M['manifest_cases']:
            with self.subTest(case['name']):
                doc = patched(R5_DOCS[case['manifest']], case['patch'])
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
        for case in R5M['set_cases']:
            with self.subTest(case['name']):
                docs, core = copy.deepcopy(R5_DOCS), R5M['core']
                for patch in case['patch']:
                    if patch.get('core'):
                        core = patched(core, [patch])
                    else:
                        docs[patch['manifest']] = patched(docs[patch['manifest']], [patch])
                policy = dict(R5M['route_policy'], **case.get('route_policy_patch', {}))
                if case['expected'] == 'accept':
                    self.assertEqual(sorted(cc.verify_set(list(docs.values()), core, policy)), sorted(docs))
                else:
                    with self.assertRaises(ValueError) as caught:
                        cc.verify_set(list(docs.values()), core, policy)
                    self.assertNotIsInstance(caught.exception, ValidationError)
                    self.assertIn(case['reason'], str(caught.exception))

    def test_authorization(self):
        docs = list(R5_DOCS.values())
        for case in R5M['authorization']:
            with self.subTest(case['name']):
                payload = {'route': case['route'], 'method': case['method'], 'path': case['path'], 'query': '',
                           'headers': [], 'timeout_ms': 30000, 'context': case['context']}
                env = {'protocol_version': 1, 'request_id': 'az-5', 'operation': 'http', 'payload': payload}
                self.assertEqual(cc.check_envelope(env), 'request')
                run(self, lambda: cc.check_inbound(BY_NAME[case['capability']], env, case['minor']) or 'ok',
                    case['expect'])
                if case['minor'] >= 2:
                    run(self, lambda: cc.authorize_http(docs, payload, R5M['core']) and 'ok', case['expect'])
                self.assertEqual(cc.needs_receipt(env, docs), case['receipt'])


class Revision5Wire(unittest.TestCase):
    def test_digest_collisions(self):
        spec = R5W['digest']
        for pair in spec['pairs']:
            with self.subTest(pair):
                a, b = r5_env(pair['a']), r5_env(pair['b'])
                self.assertEqual(cc.request_digest(a, 'v1') == cc.request_digest(b, 'v1'), pair['v1_equal'])
                self.assertEqual(cc.request_digest(a) == cc.request_digest(b), pair['v2_equal'])
        for name, row in spec['digests'].items():
            self.assertEqual(cc.request_digest(r5_env(name), 'v1'), row['v1'], name)
            self.assertEqual(cc.request_digest(r5_env(name), 'v2'), row['v2'], name)
        self.assertEqual(cc.DIGEST_VERSION, 'v2')
        for row in spec['exact_canonical']:
            self.assertEqual(cc.canonical_exact(cc.strict_loads(row['input'].encode())).decode(), row['canonical'])

    def test_collision_receipts(self):
        spec = R5W['digest']['receipts']
        receipts = cc.Receipts(spec['ttl_ms'])
        for i, step in enumerate(spec['steps']):
            with self.subTest(i=i, step=step['op']):
                env = r5_env(step['request'])
                if step['op'] == 'begin':
                    self.assertEqual(list(receipts.begin(env, step['at'])), step['expect'])
                elif step['op'] == 'commit':
                    receipts.commit(env, step['result'], step['at'])
                else:
                    receipts.restore(env, step['result'], step['expires'], step['version'])

    def test_collision_fails_old_rule(self):
        # The same sequence with every receipt keyed by digest v1 replays the wrong result.
        old = cc.Receipts(600000)
        a, b = r5_env('big-a'), r5_env('big-b')
        old.restore(a, {'Ok': {'quota': 9007199254740993}}, 10 ** 9, 'v1')
        self.assertEqual(cc.request_digest(a, 'v1'), cc.request_digest(b, 'v1'))
        # Under the old rule (v1 rows without the exactness check) b would get a's result;
        # revision 5 answers uncertain for a restored v1 row and conflict for a v2 row.
        self.assertEqual(old.begin(b, 0), ('replay', {'Err': 'uncertain'}))
        new = cc.Receipts(600000)
        new.commit(a, {'Ok': {'quota': 9007199254740993}}, 0)
        self.assertEqual(new.begin(b, 1), ('replay', {'Err': 'conflict'}))

    def test_numbers(self):
        spec = R5W['numbers']
        self.assertEqual(cc.MAX_NUMBER_CHARS, 1024)
        for row in spec['frames']:
            with self.subTest(row['name']):
                if row['expect'] == 'close':
                    self.assertRaises(cc.Close, cc.strict_loads, row['text'].encode())
                else:
                    cc.strict_loads(row['text'].encode())
        for row in spec['send']:
            with self.subTest(row['name']):
                env = {'protocol_version': 1, 'request_id': 'n-1', 'operation': 'event',
                       'payload': {'topic': 'a.b', 'major': 1, 'data': {'n': 7 * 10 ** (row['digits'] - 1)}}}
                run(self, lambda: cc.encode_frame(env) and 'ok', row['expect'])

    def test_hello(self):
        spec = R5W['hello']
        handles = {h: tuple(b) for h, b in WIRE['core']['handles'].items()}
        for name in ('retry', 'downgrade', 'limit'):
            host = cc.Host(WIRE['core']['contract'], handles, manifest=AUDIO)
            if name == 'downgrade':
                host.register('audio', 7)
                host.restart(receipts_persisted=False)
                host.registered.discard(('audio', 7))
            connection = host.connect()
            for i, step in enumerate(spec[name]):
                with self.subTest(sequence=name, i=i):
                    body = step['text'].encode()
                    try:
                        outcome, value = connection.receive(struct.pack('>I', len(body)) + body)
                    except cc.Close:
                        outcome, value = 'close', None
                    except cc.Fault as fault:
                        outcome, value = fault.fault, None
                    self.assertEqual(outcome, step['expect'])
                    if 'result' in step:
                        self.assertEqual(value, step['result'])
                        cc.check_hello_result(value, value['contract']['minor'])
                    self.assertEqual(connection.closed, step.get('closed', False) or outcome == 'close')
        for row in spec['results']:
            with self.subTest(row['name']):
                run(self, lambda: cc.check_hello_result(row['result'], row['minor']) and 'ok', row['expect'])
                if row['expect'] == 'ok':
                    self.assertEqual(cc.reconnect_core_receipts(row['result']), row['core_receipts'])

    def test_fences(self):
        spec = R5W['fences']
        receipts = cc.Receipts(600000)
        for i, step in enumerate(spec['steps']):
            with self.subTest(i=i, step=step['op']):
                env = parse(spec['requests'][step['request']])
                if step['op'] == 'begin':
                    self.assertEqual(list(receipts.begin(env, step['at'])), step['expect'])
                elif step['op'] == 'cancel':
                    receipts.cancel(env, step['at'], step['effect_started'])
                else:
                    self.assertEqual(receipts.finish(env, step['result'], step['at']), step['expect'])
        for row in spec['connection_loss']:
            self.assertEqual(cc.on_connection_loss(row['inflight'], row['will_reconnect']), row['expect'])

    def test_leases(self):
        spec = R5W['leases']
        manifests = {'audio-leased': spec['audio-leased'], 'none': {'resources': []}, 'example.credential': CRED}
        for case in spec['cases']:
            with self.subTest(case['name']):
                if case['leases'] is not None:
                    env = {'protocol_version': 1, 'request_id': 'life-5', 'operation': 'lifecycle',
                           'payload': {'phase': 'register', 'generation': 7, 'timeout_ms': 5000, 'leases': case['leases']}}
                    self.assertEqual(cc.check_envelope(env), 'request')
                run(self, lambda: cc.check_lease_grants(manifests[case['manifest']], case['leases'], case['minor']) or 'ok',
                    case['expect'])
        for row in spec['enforcement']:
            self.assertEqual(cc.network_enforcement(row['provider']), row['expect'])
        grant = spec['egress']['grant']
        for row in spec['egress']['cases']:
            with self.subTest(row):
                self.assertEqual(cc.egress_allows(grant, row['protocol'], row['host'], row['port']), row['expect'])

    def test_http_framing(self):
        for row in R5W['head']:
            with self.subTest(row['name']):
                run(self, lambda: cc.check_body_headers(row['result'], row['method']), row['expect'])
                if row['method'] == 'HEAD':
                    outcome = 'ok' if row['expect'] != 'invalid_request' else 'backend_unavailable'
                    run(self, lambda: cc.check_result('http', {'Ok': row['result']}, 'http', 'HEAD') or 'ok', outcome)
        hop = R5W['hop_by_hop']
        self.assertEqual(cc.edge_request_headers(hop['request']['in']), hop['request']['expect'])
        self.assertEqual(cc.edge_response_headers('x', 'r', hop['response']['in']), hop['response']['expect'])

    def test_streams(self):
        for row in R5W['rpc_body_limit']:
            self.assertEqual(cc.rpc_body_limit(row['received'], row['limit']), row['expect'])
        for row in R5W['answered_body_close']:
            self.assertEqual(cc.answered_body_close(row['answer']), row['expect'])
            self.assertEqual(cc.request_body_end(row['expect']['close_code']), 'too_large' if row['expect']['close_code'] == 1009 else 'aborted')
        spec = R5W['stream_ids']
        for row in spec['cases']:
            env = {'operation': row['operation'], 'request_id': row['request_id']}
            run(self, lambda: cc.check_stream_id(env, set(spec['open'])) or 'ok', row['expect'])
        backoff = R5W['backoff']
        self.assertEqual(cc.reconnect_delays(), backoff['expect'])
        c = backoff['custom']
        self.assertEqual(cc.reconnect_delays(c['initial_ms'], c['max_ms'], c['give_up_ms']), c['expect'])
        self.assertLess(sum(backoff['expect']), cc.RECONNECT_GIVE_UP_MS)
        self.assertEqual(max(backoff['expect']), cc.RECONNECT_MAX_DELAY_MS)

    def test_credential_edge(self):
        spec = R5W['credential_edge']
        routes = {r['id']: r for r in CRED['routes']}
        for row in spec['cases']:
            with self.subTest(row):
                self.assertEqual(list(cc.edge_credential(routes[row['route']], row['headers'], row['query'])), row['expect'])
        env = parse(spec['log']['text'])
        view = cc.log_view(env)
        self.assertEqual(view['payload']['context']['credential'], spec['log']['expect_credential'])
        self.assertNotIn(spec['log']['secret'], json.dumps(view))
        self.assertIn(spec['log']['secret'], json.dumps(env))  # the frame itself is unchanged

    def test_cookies(self):
        spec = R5W['cookies']
        for row in spec['cases']:
            with self.subTest(row):
                got = cc.edge_response_headers('identity-services', row['route'], [['set-cookie', row['value']]],
                                               spec['policy'], row['plain_http'], spec['now'])
                self.assertEqual(got != [], row['expect'])
        for row in spec['unlisted']:
            got = cc.edge_response_headers('identity-services', row['route'], [['set-cookie', row['value']]],
                                           spec['unlisted_policy'], row['plain_http'], spec['now'])
            self.assertEqual(got != [], row['expect'])

    def test_forward(self):
        routes = {r['id']: r for r in CRED['routes']}
        for row in R5W['forward']['cases']:
            with self.subTest(row):
                status, headers, body = cc.edge_forward(routes[row['route']], row['node'])
                self.assertEqual([status, headers, body], row['expect'])
                self.assertNotIn(status, (401, 403))

    def test_calls(self):
        spec = R5W['calls']
        for row in spec['timeouts']:
            with self.subTest(row['name']):
                run(self, lambda: cc.call_timeout_ms(row.get('requested_ms'), row.get('handling'), row.get('now')),
                    row['expect'])
        for row in spec['core_deadlines']:
            self.assertEqual(cc.core_call_deadline_ms(row['payload'], row['received_at'], row.get('on_behalf_of')),
                             row['expect'])

    def test_messages(self):
        for row in R5W['messages']['cases']:
            self.assertEqual(cc.application_parts(row['size'], row['max_message_bytes']), row['parts'])
            self.assertEqual(cc.websocket_message(row['size'], row['max_message_bytes'], 1), row['whole'])

    def test_frames(self):
        for row in R5W['frames']:
            with self.subTest(row['name']):
                outcome, _ = classify_r4(row)
                self.assertEqual(outcome, row['expected'])



R6M = MANIFESTS['revision_6']
R6W = WIRE['revision_6']
TYPED_DOC = MANIFESTS['manifests_r6']['example.typed']
TYPED = TYPED_DOC['manifest']
R6_DOCS = dict(R5_DOCS, **{'example.typed': TYPED_DOC})
BY_NAME.update({'example.typed': TYPED})


def padded(node):
    """A forward vector's node with node.pad applied: member grown with x until the
    compact body is exactly pad.bytes long."""
    if 'pad' not in node:
        return node
    node = dict(node)
    pad = node.pop('pad')
    value = json.loads(node['body'])
    base = len(json.dumps(value, separators=(',', ':')).encode())
    value[pad['member']] = 'x' * (pad['bytes'] - base)
    node['body'] = json.dumps(value, separators=(',', ':'))
    assert len(node['body'].encode()) == pad['bytes']
    return node


class Revision6Manifest(unittest.TestCase):
    def test_example_manifest_signature(self):
        verify = crypto_verify()
        if verify is cc.shape_verify:
            self.skipTest('cryptography with ML-DSA is not installed')
        trust = trust_table(MANIFESTS['trust'])
        [signature] = TYPED_DOC['signatures']
        self.assertEqual((signature['algorithm'], signature['key_id']), ('ml-dsa-65', 'pq-2025'))
        key = trust[(signature['algorithm'], signature['key_id'])]
        self.assertTrue(verify(TYPED_DOC, signature, key))
        tampered = patched(TYPED_DOC, [{'path': ['manifest', 'routes', 0, 'forward', 'pass_typed', 0, 'status', 1],
                                        'value': 502}])
        self.assertFalse(verify(tampered, signature, key))
        self.assertEqual(cc.admit(TYPED_DOC, trust, verify=verify), [signature])
        # Signing is unchanged: every earlier manifest verifies byte for byte.
        for name, doc in (list(DOCS.items()) + list(MANIFESTS['manifests_r4'].items())
                          + list(MANIFESTS['manifests_r5'].items())):
            for sig in doc['signatures']:
                if (sig['algorithm'], sig['key_id']) in trust:
                    self.assertTrue(verify(doc, sig, trust[(sig['algorithm'], sig['key_id'])]), name)

    def test_abi(self):
        self.assertEqual(cc.ABI_1_3, {'major': 1, 'minor': 3})
        self.assertEqual(TYPED['contract'], cc.ABI_1_3)
        self.assertEqual(cc.abi13_manifest_features(CRED), [])
        self.assertTrue(cc.abi13_manifest_features(TYPED))
        self.assertEqual(cc.negotiate(cc.ABI, cc.ABI_1_2), cc.ABI_1_2)
        self.assertEqual(R6W['forward']['inspect_bytes'], cc.FORWARD_INSPECT_BYTES)

    def test_manifest_cases(self):
        for case in R6M['manifest_cases']:
            with self.subTest(case['name']):
                doc = patched(R6_DOCS[case['manifest']], case['patch'])
                if case['expected'] == 'accept':
                    cc.verify_manifest(doc)
                elif case['reason'] == 'schema':
                    self.assertRaises(ValidationError, cc.verify_manifest, doc)
                else:
                    with self.assertRaises(ValueError) as caught:
                        cc.verify_manifest(doc)
                    self.assertNotIsInstance(caught.exception, ValidationError)
                    self.assertIn(case['reason'], str(caught.exception))

    def test_reference_check_without_schema(self):
        # A host that does not run the JSON Schema still never passes a listed 401 or 403.
        route = copy.deepcopy(TYPED['routes'][0])
        for status in (401, 403):
            route['forward']['pass_typed'][0]['status'] = [status]
            with self.assertRaises(ValueError) as caught:
                cc.check_forward_policy('example.typed', route)
            self.assertIn('never passed', str(caught.exception))

    def test_set_cases(self):
        for case in R6M['set_cases']:
            with self.subTest(case['name']):
                docs, core = copy.deepcopy(R6_DOCS), R6M['core']
                for patch in case['patch']:
                    if patch.get('core'):
                        core = patched(core, [patch])
                    else:
                        docs[patch['manifest']] = patched(docs[patch['manifest']], [patch])
                policy = R5M['route_policy']
                if case['expected'] == 'accept':
                    self.assertEqual(sorted(cc.verify_set(list(docs.values()), core, policy)), sorted(docs))
                else:
                    with self.assertRaises(ValueError) as caught:
                        cc.verify_set(list(docs.values()), core, policy)
                    self.assertNotIsInstance(caught.exception, ValidationError)
                    self.assertIn(case['reason'], str(caught.exception))


class Revision6Wire(unittest.TestCase):
    def test_forward(self):
        routes = {r['id']: r for r in TYPED['routes']}
        for row in R6W['forward']['cases']:
            with self.subTest(row['name']):
                status, headers, body = cc.edge_forward(routes[row['route']], padded(row['node']))
                self.assertEqual([status, headers, body], row['expect'])
                self.assertNotIn(status, (401, 403))
                if row['node'].get('status') in (401, 403):
                    self.assertEqual(body, cc.NODE_TOKEN_REJECTED)

    def test_forward_revision_5_unchanged(self):
        # Routes without pass_typed render exactly as revision 5 says.
        routes = {r['id']: r for r in CRED['routes']}
        for row in R5W['forward']['cases']:
            self.assertEqual(list(cc.edge_forward(routes[row['route']], row['node'])), row['expect'])

    def test_predicates_agree_with_json_schema(self):
        for row in R6W['predicates']:
            with self.subTest(row):
                if 'value_text' in row:
                    value = cc.strict_loads(row['value_text'].encode())
                    plain = json.loads(row['value_text'])
                else:
                    value = plain = row['value']
                self.assertEqual(cc.typed_match(row['schema'], value), row['expect'])
                self.assertEqual(Draft202012Validator(row['schema']).is_valid(plain), row['expect'])
        # The forward cases' matchers agree with JSON Schema on every document too.
        routes = {r['id']: r for r in TYPED['routes']}
        for row in R6W['forward']['cases']:
            node = padded(row['node'])
            document = cc.forward_inspect(node) if 'status' in node else None
            if document is None:
                continue
            plain = json.loads(node['body'])
            for matcher in routes[row['route']].get('forward', {}).get('pass_typed', []):
                self.assertEqual(cc.typed_match(matcher['body'], document),
                                 Draft202012Validator(matcher['body']).is_valid(plain), row['name'])

    def test_fault_code_frames(self):
        for row in R6W['fault_codes']['frames']:
            with self.subTest(row['name']):
                outcome, value = classify_r4(row)
                self.assertEqual(outcome, row['expected'])
                if outcome == 'accept':
                    self.assertEqual(value, json.loads(row['text'])['result'])

    def test_fault_code_rules(self):
        spec = R6W['fault_codes']
        for row in spec['send']:
            self.assertEqual(cc.fault_result(row['fault'], row['code'], row['minor']), row['expect'])
        for row in spec['relay']:
            self.assertEqual(cc.result_at(row['result'], row['minor']), row['expect'])
        for row in spec['edge']:
            self.assertEqual(list(cc.edge_fault(row['profile'], row['result'])), row['expect'])
            # The fault alone decides the status.
            self.assertEqual(row['expect'][0], cc.http_status(row['result']['Err']))

    def test_hello(self):
        spec = R6W['hello']
        handles = {h: tuple(b) for h, b in WIRE['core']['handles'].items()}
        for row in spec['cases']:
            with self.subTest(row):
                connection = cc.Connection(WIRE['core']['contract'], handles, manifest=BY_NAME[spec['manifest']])
                env = {'protocol_version': 1, 'request_id': 'hello-6', 'operation': 'hello',
                       'payload': {'contract': row['offered'], 'launch_handle': 'lh-audio-7f3a9c2e'}}
                body = json.dumps(env).encode()
                try:
                    outcome, _ = connection.receive(struct.pack('>I', len(body)) + body)
                except cc.Fault as fault:
                    outcome = fault.fault
                self.assertEqual(outcome, row['expect'])


R7M = MANIFESTS['revision_7']
R7W = WIRE['revision_7']
SESSION_DOC = MANIFESTS['manifests_r7']['example.session']
SESSION = SESSION_DOC['manifest']
R7_DOCS = dict(R6_DOCS, **{'example.session': SESSION_DOC})
BY_NAME.update({'example.session': SESSION})


class Revision7Manifest(unittest.TestCase):
    def test_example_manifest_signature(self):
        verify = crypto_verify()
        if verify is cc.shape_verify:
            self.skipTest('cryptography with ML-DSA is not installed')
        trust = trust_table(MANIFESTS['trust'])
        [signature] = SESSION_DOC['signatures']
        self.assertEqual((signature['algorithm'], signature['key_id']), ('ml-dsa-65', 'pq-2025'))
        key = trust[(signature['algorithm'], signature['key_id'])]
        self.assertTrue(verify(SESSION_DOC, signature, key))
        tampered = patched(SESSION_DOC, [{'path': ['manifest', 'routes', 4, 'browser_session'], 'value': 'optional'}])
        self.assertFalse(verify(tampered, signature, key))
        self.assertEqual(cc.admit(SESSION_DOC, trust, verify=verify), [signature])
        # Signing is unchanged: every earlier manifest verifies byte for byte.
        for name, doc in (list(DOCS.items()) + list(MANIFESTS['manifests_r4'].items())
                          + list(MANIFESTS['manifests_r5'].items()) + list(MANIFESTS['manifests_r6'].items())):
            for sig in doc['signatures']:
                if (sig['algorithm'], sig['key_id']) in trust:
                    self.assertTrue(verify(doc, sig, trust[(sig['algorithm'], sig['key_id'])]), name)

    def test_abi(self):
        self.assertEqual(cc.ABI_1_4, {'major': 1, 'minor': 4})
        self.assertEqual(SESSION['contract'], cc.ABI_1_4)
        self.assertEqual(R7M['core']['contract'], cc.ABI_1_4)
        self.assertEqual(cc.abi14_manifest_features(TYPED), [])
        self.assertEqual(cc.abi14_manifest_features(SESSION),
                         ['route authorize browser_session', 'route userinfo browser_session',
                          'route device browser_session'])
        self.assertEqual(cc.negotiate(cc.ABI, cc.ABI_1_3), cc.ABI_1_3)

    def test_manifest_cases(self):
        for case in R7M['manifest_cases']:
            with self.subTest(case['name']):
                doc = patched(R7_DOCS[case['manifest']], case['patch'])
                if case['expected'] == 'accept':
                    cc.verify_manifest(doc)
                elif case['reason'] == 'schema':
                    self.assertRaises(ValidationError, cc.verify_manifest, doc)
                else:
                    with self.assertRaises(ValueError) as caught:
                        cc.verify_manifest(doc)
                    self.assertNotIsInstance(caught.exception, ValidationError)
                    self.assertIn(case['reason'], str(caught.exception))

    def test_reference_check_without_schema(self):
        # A host that does not run the JSON Schema still refuses every misplaced field.
        base = SESSION['routes'][0]
        rows = [({'browser_session': 'required'}, 'must be optional'),
                ({'auth': 'required', 'scope': 'read'}, 'needs auth none'),
                ({'kind': 'websocket'}, 'is for http routes'),
                ({'methods': ['GET', 'POST']}, 'allows only GET, HEAD and OPTIONS')]
        for change, reason in rows:
            route = dict(copy.deepcopy(base), **change)
            if change.get('auth') == 'required':
                del route['auth']
            with self.assertRaises(ValueError) as caught:
                cc.check_optional_session('example.session', route)
            self.assertIn(reason, str(caught.exception))

    def test_set_cases(self):
        for case in R7M['set_cases']:
            with self.subTest(case['name']):
                docs, core = copy.deepcopy(R7_DOCS), R7M['core']
                for patch in case['patch']:
                    if patch.get('core'):
                        core = patched(core, [patch])
                    else:
                        docs[patch['manifest']] = patched(docs[patch['manifest']], [patch])
                policy = dict(R7M['route_policy'], **case.get('route_policy_patch', {}))
                if case['expected'] == 'accept':
                    self.assertEqual(sorted(cc.verify_set(list(docs.values()), core, policy)), sorted(docs))
                else:
                    with self.assertRaises(ValueError) as caught:
                        cc.verify_set(list(docs.values()), core, policy)
                    self.assertNotIsInstance(caught.exception, ValidationError)
                    self.assertIn(case['reason'], str(caught.exception))

    def test_authorization(self):
        docs = list(R7_DOCS.values())

        def inbound(env, minor):
            cc.check_envelope(env)
            cc.check_inbound(BY_NAME['example.session'], env, minor)
            return 'ok'

        for case in R7M['authorization']:
            with self.subTest(case['name']):
                payload = {'route': case['route'], 'method': case['method'], 'path': case['path'], 'query': '',
                           'headers': [], 'timeout_ms': 30000, 'context': case['context']}
                env = {'protocol_version': 1, 'request_id': 'az-7', 'operation': 'http', 'payload': payload}
                run(self, lambda: inbound(env, case['minor']), case['expect'])
                if case['minor'] >= 4:
                    # The core's own recheck before dispatch, without the schema.
                    run(self, lambda: cc.authorize_http(docs, payload, R7M['core']) and 'ok', case['expect'])
                self.assertEqual(cc.needs_receipt(env, docs), case['receipt'])

    def test_receipt_class(self):
        # As auth none: by method. Only safe methods are allowed, so never a receipt.
        for route in SESSION['routes']:
            if cc.optional_session(route):
                self.assertEqual(cc.route_class(route), 'read')
                self.assertFalse(cc.route_needs_receipt(route))


class Revision7Wire(unittest.TestCase):
    def test_edge(self):
        routes = {r['id']: r for r in SESSION['routes']}
        sessions = R7W['sessions']
        for row in R7W['edge']['cases']:
            with self.subTest(row['name']):
                got = cc.edge_optional_session(routes[row['route']], row['headers'], sessions)
                self.assertEqual(got, row['expect'])
                if got:
                    # What the edge adds is a valid context for the route, at 1.4 only.
                    payload = {'route': row['route'], 'method': 'GET', 'path': routes[row['route']]['path'],
                               'query': '', 'headers': [], 'timeout_ms': 30000, 'context': got}
                    env = {'protocol_version': 1, 'request_id': 'edge-7', 'operation': 'http', 'payload': payload}
                    self.assertEqual(cc.check_envelope(env), 'request')
                    self.assertIsNone(cc.check_inbound(SESSION, env, 4))
                    if 'auth_failed' in got:
                        run(self, lambda: cc.check_inbound(SESSION, env, 3), 'invalid_request')

    def test_request(self):
        spec = R7W['edge']['request']
        route = next(r for r in SESSION['routes'] if r['id'] == spec['route'])
        credential, headers, query = cc.edge_credential(route, spec['headers'], spec['query'])
        context = dict(cc.edge_optional_session(route, spec['headers'], R7W['sessions']), credential=credential)
        self.assertEqual(context, spec['expect_context'])
        self.assertEqual(cc.edge_request_headers(headers), spec['expect_headers'])
        payload = {'route': route['id'], 'method': 'GET', 'path': route['path'], 'query': query,
                   'headers': cc.edge_request_headers(headers), 'timeout_ms': 30000, 'context': context}
        env = {'protocol_version': 1, 'request_id': 'edge-7r', 'operation': 'http', 'payload': payload}
        self.assertIsNone(cc.check_inbound(SESSION, env, 4))
        self.assertNotIn('ozma_session', json.dumps(payload['headers']))

    def test_hello(self):
        spec = R7W['hello']
        handles = {h: tuple(b) for h, b in WIRE['core']['handles'].items()}
        for row in spec['cases']:
            with self.subTest(row):
                connection = cc.Connection(WIRE['core']['contract'], handles, manifest=BY_NAME[spec['manifest']])
                env = {'protocol_version': 1, 'request_id': 'hello-7', 'operation': 'hello',
                       'payload': {'contract': row['offered'], 'launch_handle': 'lh-audio-7f3a9c2e'}}
                body = json.dumps(env).encode()
                try:
                    outcome, _ = connection.receive(struct.pack('>I', len(body)) + body)
                except cc.Fault as fault:
                    outcome = fault.fault
                self.assertEqual(outcome, row['expect'])


R8M = MANIFESTS['revision_8']
R8W = WIRE['revision_8']
MEDIA_DOC = MANIFESTS['manifests_r8']['example.media']
MEDIA = MEDIA_DOC['manifest']
R8_DOCS = dict(R7_DOCS, **{'example.media': MEDIA_DOC})
BY_NAME.update({'example.media': MEDIA})


class Revision8Manifest(unittest.TestCase):
    def test_example_manifest_signature(self):
        verify = crypto_verify()
        if verify is cc.shape_verify:
            self.skipTest('cryptography with ML-DSA is not installed')
        trust = trust_table(MANIFESTS['trust'])
        [signature] = MEDIA_DOC['signatures']
        self.assertEqual((signature['algorithm'], signature['key_id']), ('ml-dsa-65', 'pq-2025'))
        key = trust[(signature['algorithm'], signature['key_id'])]
        self.assertTrue(verify(MEDIA_DOC, signature, key))
        tampered = patched(MEDIA_DOC, [{'path': ['manifest', 'routes', 0, 'forward', 'content_types', 1],
                                        'value': 'text/html'}])
        self.assertFalse(verify(tampered, signature, key))
        self.assertEqual(cc.admit(MEDIA_DOC, trust, verify=verify), [signature])
        # Signing is unchanged: every earlier manifest verifies byte for byte.
        for name, doc in (list(DOCS.items()) + list(MANIFESTS['manifests_r4'].items())
                          + list(MANIFESTS['manifests_r5'].items()) + list(MANIFESTS['manifests_r6'].items())
                          + list(MANIFESTS['manifests_r7'].items())):
            for sig in doc['signatures']:
                if (sig['algorithm'], sig['key_id']) in trust:
                    self.assertTrue(verify(doc, sig, trust[(sig['algorithm'], sig['key_id'])]), name)

    def test_abi(self):
        revision_8_abi = {'major': 1, 'minor': 5}
        self.assertEqual(MEDIA['contract'], revision_8_abi)
        self.assertEqual(R8M['core']['contract'], revision_8_abi)
        self.assertEqual(cc.abi15_manifest_features(SESSION), [])
        self.assertEqual(cc.abi15_manifest_features(TYPED), [])
        self.assertEqual(cc.abi15_manifest_features(MEDIA),
                         ['route hls forward content_types', 'route logs forward content_types'])
        self.assertEqual(cc.negotiate(cc.ABI, cc.ABI_1_4), cc.ABI_1_4)

    def test_manifest_cases(self):
        for case in R8M['manifest_cases']:
            with self.subTest(case['name']):
                doc = patched(R8_DOCS[case['manifest']], case['patch'])
                if case['expected'] == 'accept':
                    cc.verify_manifest(doc)
                elif case['reason'] == 'schema':
                    self.assertRaises(ValidationError, cc.verify_manifest, doc)
                else:
                    with self.assertRaises(ValueError) as caught:
                        cc.verify_manifest(doc)
                    self.assertNotIsInstance(caught.exception, ValidationError)
                    self.assertIn(case['reason'], str(caught.exception))

    def test_reference_check_without_schema(self):
        # A host that does not run the JSON Schema still refuses every malformed list.
        base = MEDIA['routes'][0]
        rows = [([], 'must be 1 to 16 distinct'),
                ([f'video/x-t{i}' for i in range(17)], 'must be 1 to 16 distinct'),
                (['video/mp2t', 'video/mp2t'], 'must be 1 to 16 distinct'),
                (['Video/MP2T'], 'is not a lowercase type/subtype'),
                (['text/plain; charset=utf-8'], 'is not a lowercase type/subtype'),
                (['video/*'], 'is not a lowercase type/subtype'),
                (['*/*'], 'is not a lowercase type/subtype'),
                (['video'], 'is not a lowercase type/subtype'),
                (['video/mp2t\n'], 'is not a lowercase type/subtype')]
        for types, reason in rows:
            route = copy.deepcopy(base)
            route['forward']['content_types'] = types
            with self.assertRaises(ValueError) as caught:
                cc.check_forward_policy('example.media', route)
            self.assertIn(reason, str(caught.exception))

    def test_set_cases(self):
        for case in R8M['set_cases']:
            with self.subTest(case['name']):
                docs, core = copy.deepcopy(R8_DOCS), R8M['core']
                for patch in case['patch']:
                    if patch.get('core'):
                        core = patched(core, [patch])
                    else:
                        docs[patch['manifest']] = patched(docs[patch['manifest']], [patch])
                policy = R7M['route_policy']
                if case['expected'] == 'accept':
                    self.assertEqual(sorted(cc.verify_set(list(docs.values()), core, policy)), sorted(docs))
                else:
                    with self.assertRaises(ValueError) as caught:
                        cc.verify_set(list(docs.values()), core, policy)
                    self.assertNotIsInstance(caught.exception, ValidationError)
                    self.assertIn(case['reason'], str(caught.exception))


class Revision8Objects(unittest.TestCase):
    def test_abi(self):
        doc = patched(MEDIA_DOC, [{'path': ['manifest', 'objects'], 'value': [R8M['objects']['type']]}])
        self.assertIn('objects', cc.abi15_manifest_features(doc['manifest']))
    def test_acl_shapes_are_schema_valid(self):
        schema = json.loads(cc.MANIFEST_SCHEMA.read_text())
        spec = R8M['objects']
        for acl in (spec['acl'], spec['limit']['acl']):
            validator = Draft202012Validator({'$ref': '#/$defs/objectAcl', '$defs': schema['$defs']})
            self.assertEqual(list(validator.iter_errors(acl)), [])
        too_many = copy.deepcopy(spec['limit']['acl'])
        too_many['grants'].append({'grantee': {'kind': 'user', 'id': 'u-64'}, 'actions': ['read']})
        self.assertFalse(Draft202012Validator({'$ref': '#/$defs/objectAcl', '$defs': schema['$defs']})
                         .is_valid(too_many))

    def test_checks(self):
        spec = R8M['objects']
        declared = spec['type']['actions']
        for row in spec['checks']:
            with self.subTest(row['name']):
                try:
                    got = cc.object_allows(declared, spec['acl'], row['who'], row['action'], spec['now_ms'])
                except cc.Fault as fault:
                    got = fault.fault
                self.assertEqual(got, row['expect'])

    def test_changes(self):
        spec = R8M['objects']
        declared = spec['type']['actions']
        for row in spec['changes']:
            with self.subTest(row['name']):
                try:
                    after = cc.object_change_grant(declared, copy.deepcopy(spec['acl']), row['who'], row['grantee'],
                                                   row['actions'], spec['now_ms'], row.get('expires_at_ms'))
                except cc.Fault as fault:
                    self.assertEqual(fault.fault, row['expect'])
                    continue
                self.assertNotIn('expect', row)
                mine = [g for g in after['grants'] if g['grantee'] == row['grantee']]
                self.assertEqual(mine, [row['expect_grant']] if row['expect_grant'] else [])
                self.assertEqual([g for g in after['grants'] if g['grantee'] != row['grantee']],
                                 [g for g in spec['acl']['grants'] if g['grantee'] != row['grantee']])
                self.assertEqual(after['owner'], spec['acl']['owner'])

    def test_limit(self):
        spec = R8M['objects']
        limit = spec['limit']
        owner = {'principal': limit['acl']['owner'], 'scopes': ['read']}
        for row in limit['cases']:
            with self.subTest(row['name']):
                try:
                    cc.object_change_grant(spec['type']['actions'], copy.deepcopy(limit['acl']), owner,
                                           row['grantee'], limit['actions'], spec['now_ms'])
                    got = 'ok'
                except cc.Fault as fault:
                    got = fault.fault
                self.assertEqual(got, row['expect'])

    def test_reference_check_without_schema(self):
        rows = [([], 'must declare 1 to 32'),
                ([{'type': 'Bad', 'actions': ['read']}], 'is not an object type name'),
                ([{'type': 'a', 'actions': ['read', 'X']}], 'is not an action name'),
                ([{'type': 'a', 'actions': ['stop']}], 'must have the read action'),
                ([{'type': 'a', 'actions': ['read', 'read']}], 'distinct actions')]
        for objects, reason in rows:
            with self.assertRaises(ValueError) as caught:
                cc.check_objects('example.media', objects)
            self.assertIn(reason, str(caught.exception))


R9W = WIRE['revision_9']


class Revision9Credentials(unittest.TestCase):
    def test_edge_preserves_order_and_strips_every_source(self):
        spec = R9W['credential_context']
        route = spec['route']
        for row in spec['cases']:
            with self.subTest(row['name']):
                credentials, headers, query = cc.edge_credentials(route, row['headers'], row['query'])
                self.assertEqual(credentials, row['expect_credentials'])
                self.assertEqual(headers, row['expect_headers'])
                self.assertEqual(query, row['expect_query'])

    def test_context_order_validation_and_abi_gate(self):
        spec = R9W['credential_context']
        route = spec['route']
        cc.check_context(route, spec['valid_context'], minor=6)
        for row in spec['invalid_contexts']:
            with self.subTest(row['name']):
                run(self, lambda: cc.check_context(route, row['context'], minor=6) or 'ok', row['expect'])
        run(self, lambda: cc.check_context(route, spec['valid_context'], minor=5) or 'ok', 'invalid_request')
        single_source = copy.deepcopy(route)
        single_source['credential']['sources'] = single_source['credential']['sources'][:1]
        single_value = {'credential': spec['valid_context']['credentials'][0]}
        self.assertIsNone(cc.check_context(single_source, single_value, minor=6))

    def test_wire_feature_gate_and_redaction(self):
        spec = R9W['credential_context']
        context = spec['valid_context']
        env = {'operation': 'http', 'payload': {'context': context}}
        self.assertEqual(cc.abi16_features(env), ['http context credentials'])
        run(self, lambda: cc.check_abi(env, 5) or 'ok', 'invalid_request')
        self.assertIsNone(cc.check_abi(env, 6))
        logged = cc.log_view(parse(spec['log']['text']))
        serialized = json.dumps(logged)
        for secret in spec['log']['secrets']:
            self.assertNotIn(secret, serialized)
        self.assertEqual(logged['payload']['context']['credential']['value'], cc.REDACTED)
        self.assertTrue(all(item['value'] == cc.REDACTED
                            for item in logged['payload']['context']['credentials']))
        for name in ('objectType', 'objectGrantee', 'objectGrant', 'objectAcl'):
            self.assertIn(name, json.loads(cc.MANIFEST_SCHEMA.read_text())['$defs'])



class Revision8Wire(unittest.TestCase):
    def check_forward(self, routes, rows):
        for row in rows:
            with self.subTest(row['name']):
                status, headers, body = cc.edge_forward(routes[row['route']], row['node'])
                self.assertEqual([status, headers, body], row['expect'])
                self.assertNotIn(status, (401, 403))
                route = routes[row['route']]
                types = route.get('forward', {}).get('content_types')
                kinds = [v for n, v in headers if n == 'content-type']
                if types is not None:
                    # Every answer is nosniff, and a passed body has a listed type, the
                    # edge's JSON or (204, 304) none.
                    self.assertEqual(headers[-1], ['x-content-type-options', 'nosniff'])
                    self.assertTrue(len(kinds) <= 1)
                    if kinds:
                        self.assertIn(kinds[0], types + ['application/json'])
                    else:
                        self.assertIn(status, (204, 304))
                if body == 'node' and status >= 400 and route['forward'].get('errors', 'map') == 'map':
                    # A passed typed document is always JSON.
                    self.assertEqual(kinds, ['application/json'])

    def test_forward(self):
        self.check_forward({r['id']: r for r in MEDIA['routes']}, R8W['forward']['cases'])

    def test_typed_documents_are_json_at_1_3(self):
        self.check_forward({r['id']: r for r in TYPED['routes']}, R8W['typed_r6']['cases'])

    def test_earlier_forward_vectors_unchanged(self):
        for routes, rows in (({r['id']: r for r in CRED['routes']}, R5W['forward']['cases']),
                             ({r['id']: r for r in TYPED['routes']}, R6W['forward']['cases'])):
            for row in rows:
                self.assertEqual(list(cc.edge_forward(routes[row['route']], padded(row['node']))), row['expect'])

    def test_media_type(self):
        rows = [([['Content-Type', 'video/MP2T; x=1']], 'video/mp2t'), ([['content-type', ' text/plain\t']], 'text/plain'),
                ([], None), ([['content-type', '']], None), ([['content-type', ';charset=x']], None),
                ([['content-type', 'a/b'], ['Content-Type', 'a/b']], None)]
        for headers, expect in rows:
            self.assertEqual(cc.node_media_type(headers), expect, headers)

    def test_lease_grants(self):
        spec = R8W['lease_grants']
        manifest = BY_NAME[spec['manifest']]
        for lease in manifest['resources']:
            self.assertEqual(cc.lease_overlap(lease), spec['overlap'][lease['id']])
        for case in spec['cases']:
            with self.subTest(case['name']):
                env = {'protocol_version': 1, 'request_id': 'life-8', 'operation': 'lifecycle',
                       'payload': {'phase': 'register', 'generation': 7, 'timeout_ms': 5000, 'leases': case['leases']}}
                self.assertEqual(cc.check_envelope(env), 'request')
                run(self, lambda: cc.check_lease_grants(manifest, case['leases'], 5) or 'ok', case['expect'])

    def test_hello(self):
        spec = R8W['hello']
        handles = {h: tuple(b) for h, b in WIRE['core']['handles'].items()}
        for row in spec['cases']:
            with self.subTest(row):
                connection = cc.Connection(WIRE['core']['contract'], handles, manifest=BY_NAME[spec['manifest']])
                env = {'protocol_version': 1, 'request_id': 'hello-8', 'operation': 'hello',
                       'payload': {'contract': row['offered'], 'launch_handle': 'lh-audio-7f3a9c2e'}}
                body = json.dumps(env).encode()
                try:
                    outcome, _ = connection.receive(struct.pack('>I', len(body)) + body)
                except cc.Fault as fault:
                    outcome = fault.fault
                self.assertEqual(outcome, row['expect'])


if __name__ == '__main__':
    unittest.main()
