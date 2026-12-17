# SPDX-License-Identifier: MIT
"""org.ozma.crypto-suite/1 registry and org.ozma.crypto-policy/1 policy vectors.

The evaluator here is an independent fixture oracle for the pinned vectors,
written from spec/prose/core/crypto-suite.md. The Rust crate
rust/crates/ozma-crypto-suite runs the same vectors (tests/policy_vectors.rs).
"""
import copy
import hashlib
import hmac
import json
from pathlib import Path
import struct
import sys
import unittest

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from schema_registry import load_registry  # noqa: E402

SPEC = ROOT / 'spec'
GOLDEN = ROOT / 'conformance/golden'
REQUIRED = {
    'signature': {'ed25519', 'ecdsa-p256-sha256', 'ml-dsa-44', 'ml-dsa-65', 'ml-dsa-87', 'slh-dsa-sha2-128s', 'ml-dsa-65+ed25519'},
    'kem': {'x25519', 'ml-kem-768', 'ml-kem-1024', 'x25519+ml-kem-768'},
    'aead': {'xchacha20-poly1305', 'chacha20-poly1305', 'aes-256-gcm'},
    'hash': {'sha-256', 'sha-384', 'sha-512', 'blake3'},
    'kdf': {'hkdf-sha256', 'hkdf-sha384'},
    'mac': {'hmac-sha256'},
    'password-hash': {'argon2id'},
}
BLOCK = {'signature': 0, 'kem': 0x100, 'aead': 0x200, 'hash': 0x300, 'kdf': 0x400, 'mac': 0x500, 'password-hash': 0x600}
SEVERITY = ['recommended', 'allowed', 'deprecated', 'forbidden']


def load(path):
    return json.loads(Path(path).read_text())


def validators():
    suite = load(SPEC / 'schemas/core/crypto-suite-v1.schema.json')
    policy = load(SPEC / 'schemas/core/crypto-policy-v1.schema.json')
    for schema in (suite, policy):
        Draft202012Validator.check_schema(schema)
    registry = Registry().with_resources([(s['$id'], Resource.from_contents(s)) for s in (suite, policy)])
    return Draft202012Validator(suite, registry=registry), Draft202012Validator(policy, registry=registry)


def def_validator(name):
    suite, _ = validators()
    return Draft202012Validator({'$ref': f"{suite.schema['$id']}#/$defs/{name}"}, registry=suite._registry)


def check_registry(doc):
    """Cross-entry rules the schema cannot express. Returns {id: entry}."""
    entries, codes, names = {}, set(), set()
    for e in doc['algorithms']:
        for name in [e['id'], *e.get('aliases', [])]:
            assert name not in names, f'duplicate id or alias {name}'
            names.add(name)
        assert e['code'] not in codes, f'duplicate code {e["code"]}'
        codes.add(e['code'])
        assert e['code'] & 0xff00 == BLOCK[e['purpose']] and e['code'] != 0, e['id']
        last, prev = -1, SEVERITY.index(e['status'])
        for t in e.get('transitions', []):
            assert t['from'] > last and SEVERITY.index(t['status']) > prev, e['id']
            last, prev = t['from'], SEVERITY.index(t['status'])
        entries[e['id']] = e
    for e in entries.values():
        if e['class'] != 'hybrid':
            continue
        parts = [entries[c] for c in e['components']]
        assert all(p['purpose'] == e['purpose'] and p['class'] != 'hybrid' for p in parts), e['id']
        assert {p['class'] for p in parts} >= {'classical', 'post-quantum'}, e['id']
        if e['construction'] == 'ozma-composite-v1':
            assert e['components'] == e['id'].split('+'), 'composite components follow ID order'
            for field in ('public_key', 'signature', 'seed'):
                assert e['sizes'][field] == sum(p['sizes'][field] for p in parts), (e['id'], field)
    seen = set()
    for d in doc.get('signing_domains', []):
        for f in d['formats']:
            for a in f.get('algorithms', []):
                assert entries[a]['purpose'] == 'signature'
            for s in f['domains']:
                assert s not in seen, f'domain string {s!r} in two signing domains'
                seen.add(s)
    return entries


REG = load(SPEC / 'crypto/algorithms-v1.json')
ENTRIES = check_registry(REG)
ALIASES = {a: e['id'] for e in ENTRIES.values() for a in e.get('aliases', [])}


def status_at(entry, now):
    status = entry['status']
    for t in entry.get('transitions', []):
        if t['from'] <= now:
            status = t['status']
    return status


class PolicyError(Exception):
    pass


def load_policy(doc, policy_validator):
    """Mirror of policy loading: schema, then registry cross-checks."""
    errors = list(policy_validator.iter_errors(doc))
    if errors:
        # A rule that is well-formed JSON but semantically invalid (threshold 0) is
        # caught by the schema here and by the loader in Rust; both report bad-rule.
        on_rule = all(e.absolute_path and e.absolute_path[0] == 'rule' and 'kind' in doc.get('rule', {})
                      and doc['rule']['kind'] in ('threshold', 'all-of') for e in errors)
        raise PolicyError('bad-rule' if on_rule else 'json')

    def canonical(i):
        if i in ENTRIES:
            return i
        raise PolicyError('non-canonical' if i in ALIASES else 'unknown-algorithm')
    allowed = [canonical(i) for i in doc['allowed']]
    if any(ENTRIES[i]['status'] == 'forbidden' for i in allowed):
        raise PolicyError('forbidden-in-allowed')
    forbidden = {canonical(i) for i in doc.get('forbidden', [])}
    if forbidden & set(allowed):
        raise PolicyError('allowed-and-forbidden')
    windows = {}
    for w in doc.get('windows', []):
        a = canonical(w['algorithm'])
        if a in windows or ('not_before' in w and 'not_after' in w and w['not_before'] >= w['not_after']):
            raise PolicyError('bad-window')
        windows[a] = w
    legacy = {}
    for opt in doc.get('legacy', []):
        a = canonical(opt['algorithm'])
        deprecable = ENTRIES[a]['status'] == 'deprecated' or any(t['status'] == 'deprecated' for t in ENTRIES[a].get('transitions', []))
        if a not in allowed or not deprecable or a in legacy:
            raise PolicyError('bad-legacy')
        legacy[a] = opt
    rule = doc.get('rule', {'kind': 'any'})
    sigs = [ENTRIES[i] for i in allowed if ENTRIES[i]['purpose'] == 'signature']
    if rule['kind'] == 'all-of':
        for a in rule['algorithms']:
            if canonical(a) not in [s['id'] for s in sigs]:
                raise PolicyError('bad-rule')
    if rule['kind'] == 'hybrid-required':
        classes = {s['class'] for s in sigs}
        if not ('hybrid' in classes or {'classical', 'post-quantum'} <= classes):
            raise PolicyError('bad-rule')
    return {'allowed': allowed, 'forbidden': forbidden, 'windows': windows, 'legacy': legacy, 'rule': rule}


def unusable(policy, alg, purpose, now):
    entry = ENTRIES.get(alg)
    if entry is None:
        return 'unknown-algorithm'
    if entry['purpose'] != purpose:
        return 'wrong-purpose'
    status = status_at(entry, now)
    if status == 'forbidden' or alg in policy['forbidden']:
        return 'forbidden'
    if alg not in policy['allowed']:
        return 'not-allowed'
    w = policy['windows'].get(alg)
    if w and not (w.get('not_before', 0) <= now and ('not_after' not in w or now < w['not_after'])):
        return 'outside-window'
    if status == 'deprecated' and not (alg in policy['legacy'] and now < policy['legacy'][alg]['not_after']):
        return 'deprecated'
    return None


def lp(b):
    return struct.pack('>I', len(b)) + b


def framing_of(domain_string):
    for d in REG['signing_domains']:
        for f in d['formats']:
            if domain_string in f['domains']:
                return d['id'], f
    raise KeyError(domain_string)


def framed(domain_string, alg, key_id, payload):
    _, f = framing_of(domain_string)
    d = domain_string.encode()
    if f['framing'] == 'suite-byte-v2':
        return d + b'\0' + bytes([ENTRIES[alg]['code']]) + lp(key_id.encode()) + payload
    return d + b'\0' + lp(alg.encode()) + lp(key_id.encode()) + payload


def expand(seed, n):
    return (seed * (n // len(seed) + 1))[:n]


def mock_pk(alg, key_id):
    return expand(hashlib.sha256(b'ozma-mock-key\0' + alg.encode() + b'\0' + key_id.encode()).digest(), ENTRIES[alg]['sizes']['public_key'])


def mock_sig(alg, pk, message):
    return expand(hashlib.sha256(pk + message).digest(), ENTRIES[alg]['sizes']['signature'])


def evaluate(case, policy):
    """Returns ('accepted', counted, ignored) or ('rejected', kind, ignored)."""
    domain, dstr, now = case['domain'], case['domain_string'], case['now']
    payload = case['payload'].encode()
    owner, fmt = (None, None)
    try:
        owner, fmt = framing_of(dstr)
    except KeyError:
        pass
    if owner != domain:
        return 'rejected', 'wrong-domain', {}
    if fmt['framing'] not in ('suite-byte-v2', 'algorithm-id-v1'):
        return 'rejected', 'unsupported-framing', {}
    trust = {(t['algorithm'], t['key_id']): t for t in case['trust'] if t.get('domain', domain) == domain}
    entries = []
    for s in case['signatures']:
        if s['form'] == 'raw':
            sig = bytes(s['length'])
        else:
            pk = mock_pk(s['algorithm'], s['key_id'])
            sig = bytearray(mock_sig(s['algorithm'], pk, framed(s.get('signed_domain_string', dstr), s['algorithm'], s['key_id'], payload)))
            if s['form'] == 'invalid':
                sig[0] ^= 1
            elif s['form'] == 'wrong-length':
                sig = sig[:-1]
            sig = bytes(sig)
        entries.append((s['algorithm'], s['key_id'], sig))
    if not entries:
        return 'rejected', 'empty', {}
    seen = set()
    for alg, key_id, sig in entries:
        if (alg, key_id) in seen:
            return 'rejected', 'duplicate', {}
        seen.add((alg, key_id))
        if alg in ENTRIES:
            e = ENTRIES[alg]
            if e['purpose'] != 'signature' or e['sizes']['signature'] != len(sig):
                return 'rejected', 'malformed', {}
            if unusable(policy, alg, 'signature', now) == 'forbidden':
                return 'rejected', 'forbidden', {}
        elif alg in ALIASES:
            return 'rejected', 'malformed', {}
    counted, ignored = [], {}
    for index, (alg, key_id, sig) in enumerate(entries):
        reason = unusable(policy, alg, 'signature', now)
        if reason is None and fmt.get('algorithms') and alg not in fmt['algorithms']:
            reason = 'format-algorithm'
        if reason is None:
            key = trust.get((alg, key_id))
            if key is None:
                reason = 'unknown-key'
            elif not (key.get('not_before', 0) <= now and ('not_after' not in key or now < key['not_after'])):
                reason = 'key-not-valid'
            elif sig != mock_sig(alg, mock_pk(alg, key_id), framed(dstr, alg, key_id, payload)):
                reason = 'invalid-signature'
        if reason is None:
            counted.append([alg, key_id])
        else:
            ignored[str(index)] = reason
    rule = policy['rule']
    classes = {ENTRIES[a]['class'] for a, _ in counted}
    met = {
        'any': lambda: len(counted) >= 1,
        'all': lambda: len(counted) >= 1 and not ignored,
        'threshold': lambda: len(counted) >= rule.get('count', 0),
        'all-of': lambda: all(any(a == x for a, _ in counted) for x in rule.get('algorithms', [])),
        'hybrid-required': lambda: 'hybrid' in classes or {'classical', 'post-quantum'} <= classes,
    }[rule['kind']]()
    return ('accepted', counted, ignored) if met else ('rejected', 'rule-not-met', ignored)


def transcript(purpose, offers, selected):
    out = b'ozma-crypto-negotiation-v1\0' + lp(purpose.encode()) + struct.pack('>I', len(offers))
    for o in offers:
        out += lp(o.encode())
    return (out + lp(selected.encode())).hex()


def jcs(value):
    """RFC 8785 for null, booleans, safe integers, strings, arrays, objects."""
    if isinstance(value, bool) or value is None:
        return json.dumps(value)
    if isinstance(value, float):
        raise ValueError('non-integer')
    if isinstance(value, int):
        if abs(value) > 2 ** 53 - 1:
            raise ValueError('integer-out-of-range')
        return str(value)
    if isinstance(value, str):
        out = ''
        for ch in value:
            esc = {'"': '\\"', '\\': '\\\\', '\b': '\\b', '\f': '\\f', '\n': '\\n', '\r': '\\r', '\t': '\\t'}
            out += esc.get(ch) or (f'\\u{ord(ch):04x}' if ord(ch) < 0x20 else ch)
        return f'"{out}"'
    if isinstance(value, list):
        return '[' + ','.join(jcs(v) for v in value) + ']'
    items = sorted(value.items(), key=lambda kv: kv[0].encode('utf-16-be'))
    return '{' + ','.join(jcs(k) + ':' + jcs(v) for k, v in items) + '}'


class CryptoSuiteRegistry(unittest.TestCase):
    def setUp(self):
        self.suite, self.policy = validators()

    def test_registry_document_validates_and_covers_required_algorithms(self):
        self.suite.validate(REG)
        for purpose, ids in REQUIRED.items():
            self.assertEqual({i for i, e in ENTRIES.items() if e['purpose'] == purpose}, ids, purpose)
        self.assertEqual(ENTRIES['ed25519']['code'], 1)
        self.assertEqual(ENTRIES['ml-dsa-65']['code'], 2)
        self.assertEqual(ALIASES, {'ml-dsa-65-v1': 'ml-dsa-65'})
        self.assertEqual(ENTRIES['x25519+ml-kem-768']['components'], ['ml-kem-768', 'x25519'])

    def test_embedded_crate_copies_are_identical(self):
        crate = ROOT / 'rust/crates/ozma-crypto-suite/data'
        for name in ('algorithms-v1.json', 'policy-default-v1.json'):
            self.assertEqual((crate / name).read_bytes(), (SPEC / 'crypto' / name).read_bytes(), name)

    def test_signing_domains_are_distinct(self):
        ids = [d['id'] for d in REG['signing_domains']]
        self.assertEqual(set(ids), {'component-distribution', 'device-update-contract', 'portable-app-publisher',
                                    'core-generation', 'trial-outcome', 'controller-capability'})
        self.assertEqual(len(ids), len(set(ids)))

    def test_invalid_registry_documents_are_refused(self):
        def broken(mutate):
            doc = copy.deepcopy(REG)
            mutate(doc)
            return doc
        for mutate in [lambda d: d['algorithms'][0].update(id='Ed25519'),
                       lambda d: d['algorithms'][0].update(purpose='cipher'),
                       lambda d: d['algorithms'][0].update(code=300),
                       lambda d: d['algorithms'][0]['sizes'].pop('signature'),
                       lambda d: d['algorithms'][0].update(extra=True),
                       lambda d: d['algorithms'][1].update(components=['ed25519', 'ml-dsa-87']),
                       lambda d: d.update(schema='org.ozma.crypto-suite/2')]:
            with self.subTest(mutate=mutate):
                self.assertFalse(self.suite.is_valid(broken(mutate)))
        for mutate in [lambda d: d['algorithms'][2].update(code=1),
                       lambda d: d['algorithms'][6].update(components=['ml-dsa-65', 'ml-dsa-87']),
                       lambda d: d['signing_domains'][1]['formats'][0]['domains'].append('ozma-component-release-v2')]:
            with self.subTest(mutate=mutate):
                doc = broken(mutate)
                with self.assertRaises((AssertionError, KeyError)):
                    check_registry(doc)

    def test_signature_entries_and_keys_have_one_spelling(self):
        check = def_validator('signature_entry')
        self.assertTrue(check.is_valid({'algorithm': 'ml-dsa-65', 'key_id': 'k1', 'signature': '00ff'}))
        for bad in [{'algorithm': 'ml-dsa-65', 'key_id': 'k1', 'signature': '00FF'},
                    {'algorithm': 'ML-DSA-65', 'key_id': 'k1', 'signature': '00'},
                    {'algorithm': 'ml-dsa-65', 'key_id': 'k 1', 'signature': '00'},
                    {'algorithm': 'ml-dsa-65', 'key_id': 'k1', 'signature': '00', 'note': 1}]:
            self.assertFalse(check.is_valid(bad), bad)

    def test_schema_ids_are_registered(self):
        index = load_registry(SPEC)
        self.assertEqual(index['org.ozma.crypto-suite/1'], (SPEC / 'schemas/core/crypto-suite-v1.schema.json').resolve())
        self.assertEqual(index['org.ozma.crypto-policy/1'], (SPEC / 'schemas/core/crypto-policy-v1.schema.json').resolve())
        self.assertEqual(index['https://ozma.dev/specs/crypto/algorithms-v1.json'], (SPEC / 'crypto/algorithms-v1.json').resolve())


class CryptoPolicyVectors(unittest.TestCase):
    def setUp(self):
        self.suite, self.policy = validators()
        self.vectors = load(GOLDEN / 'crypto-policy-v1.json')

    def test_policy_documents(self):
        default = load(SPEC / 'crypto/policy-default-v1.json')
        self.policy.validate(default)
        load_policy(default, self.policy)
        for case in self.vectors['policy_documents']:
            with self.subTest(case=case['name']):
                if case['valid']:
                    self.policy.validate(case['policy'])
                    load_policy(case['policy'], self.policy)
                else:
                    with self.assertRaises(PolicyError) as err:
                        load_policy(case['policy'], self.policy)
                    self.assertEqual(str(err.exception), case['error'])

    def test_a4_policies_are_valid_crypto_policy_documents(self):
        names = {c['name'] for c in self.vectors['policy_documents'] if c['valid']}
        self.assertTrue({'a4-default', 'a4-rotation-threshold', 'a4-hybrid-separate', 'a4-hybrid-composite', 'a4-ml-dsa-87'} <= names)

    def test_signature_set_cases(self):
        self.assertGreaterEqual(len(self.vectors['set_cases']), 30)
        for case in self.vectors['set_cases']:
            with self.subTest(case=case['name']):
                policy = load_policy(case['policy'], self.policy)
                outcome, detail, ignored = evaluate(case, policy)
                expect = case['expect']
                if expect['accepted']:
                    self.assertEqual(outcome, 'accepted', detail)
                    self.assertEqual(detail, expect['counted'])
                    self.assertEqual(ignored, expect.get('ignored', {}))
                else:
                    self.assertEqual((outcome, detail), ('rejected', expect['rejection']))
                    if 'ignored' in expect:
                        self.assertEqual(ignored, expect['ignored'])

    def test_negotiation_cases(self):
        for case in self.vectors['negotiation_cases']:
            with self.subTest(case=case['name']):
                policy = load_policy(case['policy'], self.policy)
                offers, expect = case['peer_offers'], case['expect']
                valid = all(def_validator('algorithm_id').is_valid(o) for o in offers)
                if not offers or len(offers) > 64 or len(set(offers)) != len(offers) or not valid:
                    self.assertEqual(expect['error'], 'malformed-offers')
                    continue
                mine = [a for a in policy['allowed'] if ENTRIES[a]['purpose'] == case['purpose']
                        and unusable(policy, a, case['purpose'], case['now']) is None and a not in case['unavailable']]
                chosen = next((a for a in mine if a in offers), None)
                if chosen is None:
                    self.assertEqual(expect['error'], 'no-common-algorithm')
                else:
                    self.assertEqual(chosen, expect['selected'])
                    self.assertEqual(transcript(case['purpose'], offers, chosen), expect['transcript'])

    def test_framing_and_canonical_json(self):
        for case in self.vectors['framing_cases']:
            d, a, k, p = case['domain'].encode(), case['algorithm'], case['key_id'], case['payload'].encode()
            message = {'suite-byte-v2': lambda: d + b'\0' + bytes([ENTRIES[a]['code']]) + lp(k.encode()) + p,
                       'algorithm-id-v1': lambda: d + b'\0' + lp(a.encode()) + lp(k.encode()) + p,
                       'composite-v1': lambda: d + b'\0' + lp(a.encode()) + p}[case['framing']]()
            self.assertEqual(message.hex(), case['message'], case['name'])
        for case in self.vectors['jcs_cases']:
            if 'canonical' in case:
                self.assertEqual(jcs(case['input']), case['canonical'])
            else:
                with self.assertRaises(ValueError) as err:
                    jcs(case['input'])
                self.assertEqual(str(err.exception), case['error'])


class CryptoKnownAnswers(unittest.TestCase):
    """Checks the KAT file's shape and recomputes what the standard library can."""

    def setUp(self):
        self.kat = load(GOLDEN / 'crypto-kat-v1.json')

    def test_every_vector_names_a_registered_algorithm_and_source(self):
        for section, vectors in self.kat.items():
            if not isinstance(vectors, list):
                continue
            for v in vectors:
                self.assertIn(v['algorithm'], ENTRIES, section)
                self.assertTrue(v['source'], section)
        covered = {v['algorithm'] for vs in self.kat.values() if isinstance(vs, list) for v in vs}
        implemented = set().union(*REQUIRED.values()) - {'slh-dsa-sha2-128s', 'argon2id'}
        self.assertEqual(implemented - covered, set())

    def test_sizes_match_the_registry(self):
        sizes = lambda a: ENTRIES[a]['sizes']
        for v in self.kat['signature_verify']:
            self.assertEqual(len(v['public_key']) // 2, sizes(v['algorithm'])['public_key'])
            self.assertEqual(len(v['signature']) // 2, sizes(v['algorithm'])['signature'])
        for v in self.kat['kem_decapsulate'] + self.kat['kem_xwing_seed']:
            self.assertEqual(len(v['ciphertext']) // 2, sizes(v['algorithm'])['ciphertext'])
            self.assertEqual(len(v['encapsulation_key']) // 2, sizes(v['algorithm'])['encapsulation_key'])
        for v in self.kat['kem_xwing_seed']:
            self.assertEqual(len(v['decapsulation_key_expanded']) // 2, sizes(v['algorithm'])['decapsulation_key'])
        for v in self.kat['ozma_composite']:
            self.assertEqual(len(v['signature']) // 2, sizes(v['algorithm'])['signature'])

    def test_stdlib_recomputes_hash_hmac_and_hkdf(self):
        names = {'sha-256': 'sha256', 'sha-384': 'sha384', 'sha-512': 'sha512'}
        for v in self.kat['hash']:
            if v['algorithm'] in names:
                self.assertEqual(hashlib.new(names[v['algorithm']], bytes.fromhex(v['message'])).hexdigest(), v['digest'])
        for v in self.kat['mac']:
            self.assertEqual(hmac.new(bytes.fromhex(v['key']), bytes.fromhex(v['message']), 'sha256').hexdigest(), v['tag'])
        for v in self.kat['kdf']:
            h = {'hkdf-sha256': 'sha256', 'hkdf-sha384': 'sha384'}[v['algorithm']]
            size = hashlib.new(h).digest_size
            prk = hmac.new(bytes.fromhex(v['salt']) or bytes(size), bytes.fromhex(v['ikm']), h).digest()
            okm, block = b'', b''
            for i in range(-(-v['length'] // size)):
                block = hmac.new(prk, block + bytes.fromhex(v['info']) + bytes([i + 1]), h).digest()
                okm += block
            self.assertEqual(okm[:v['length']].hex(), v['okm'], v['source'])

    def test_x_wing_vectors_use_the_registered_encoding(self):
        for v in self.kat['kem_xwing_seed']:
            dk = bytes.fromhex(v['decapsulation_key_expanded'])
            ek = bytes.fromhex(v['encapsulation_key'])
            # dk = dk_M || sk_X || pk_X, and ek = ek_M || pk_X with ek_M inside dk_M.
            self.assertEqual(dk[-32:], ek[-32:])
            self.assertEqual(dk[1152:1152 + 1184], ek[:1184])
            self.assertEqual(hashlib.sha3_256(ek[:1184]).digest(), dk[2336:2368])


if __name__ == '__main__':
    unittest.main()
