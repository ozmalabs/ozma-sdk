# SPDX-License-Identifier: MIT
"""Reference checks for controller capability manifests and the capability wire.

The schemas check shape. This module checks what they cannot: route templates,
precedence and conflicts across a manifest set and the core's routes, the
policy for unauthenticated routes, the scope hierarchy, wildcard subscriptions,
per-method requirements, requires resolution and acyclicity, topic ownership,
signature set rules, signing bytes and crypto policy from the crypto-suite registry, frame bounds, request IDs, ABI negotiation,
lifecycle order, receipts and their scope, deadlines, stream windows and acknowledgements,
WebSocket and body limits, on_behalf_of, rpc routing, launch-handle revocation, generation
fencing and the single fault-to-HTTP mapping.
Revision 4 (ABI 1.1) adds route principals, client certificates, trailing-slash
and root templates, http and websocket routes on one template, Host claims,
host-provider leases, content-length checks, the edge's header and query
rules, set-cookie filtering, auth_method, streamed rpc, WebSocket message
fragments, the liveness ping, readmit after a controller restart, the
exchange-call rule, WebSocket authority on close arrival, the cap on streamed
responses and late handler returns, and ABI feature gating.
Revision 5 (ABI 1.2) adds exact receipt digests (digest v2), the number length
limit, credential-carrying routes, egress ranges with enforcement reports,
hello retries on one connection, core_receipts on every 1.2 hello, required
register leases, reconnect backoff, HEAD result framing, Connection-listed
hop-by-hop headers, rpc body limits, one stream ID space per connection and
closing a request body that was answered early.
It is a fixture oracle, not a capability host.
"""
from decimal import Decimal
import base64
import hashlib
import json
import os
import re
from pathlib import Path
import struct
import sys
import time

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_SCHEMA = ROOT / 'spec/schemas/core/controller-capability-v1.schema.json'
WIRE_SCHEMA = ROOT / 'spec/schemas/core/capability-wire-v1.schema.json'

PROTOCOL_VERSION = 1
# Draft 1 defined contract ABI 1.0; revision 4 adds the 1.1 features (additive).
# A connection that negotiated 1.0 never carries a 1.1 field (abi_features).
DRAFT_ABI = {'major': 1, 'minor': 0}
ABI_1_1 = {'major': 1, 'minor': 1}
# Revision 5 adds the 1.2 features (additive): route credential, context.credential,
# egress ranges and enforcement, and core_receipts in every hello result.
ABI_1_2 = {'major': 1, 'minor': 2}
# Revision 6 adds the 1.3 features (additive): a fault code beside Err, and the
# typed-error matcher forward.pass_typed in manifests.
ABI_1_3 = {'major': 1, 'minor': 3}
# Revision 7 adds the 1.4 features (additive): route browser_session optional in
# manifests, and context.auth_failed on such a route.
ABI_1_4 = {'major': 1, 'minor': 4}
# Revision 8 adds the 1.5 features (additive, manifest only): route
# forward.content_types, the response content types an edge forward may pass, and
# objects, the object types whose per-object permissions the core keeps.
ABI = {'major': 1, 'minor': 6}
# Object permissions (revision 8): type and action grammar, the action that lets a
# grantee manage grants, and the bounds of one object's grant list.
OBJECT_TYPE = re.compile(r'[a-z0-9][a-z0-9._-]{0,63}')
OBJECT_ACTION = re.compile(r'[a-z][a-z0-9_]{0,31}')
SHARE_ACTION = 'share'
MAX_OBJECT_TYPES = 32
MAX_OBJECT_ACTIONS = 16
MAX_OBJECT_GRANTS = 64
GRANTEE_KINDS = ('user', 'node', 'service', 'role')
# A media type in forward.content_types (revision 8): lowercase type/subtype of
# RFC 9110 token characters, no parameters and no wildcard.
MEDIA_TYPE = re.compile(r'[a-z0-9][a-z0-9!#$&^_.+-]{0,63}/[a-z0-9][a-z0-9!#$&^_.+-]{0,63}')
# The browser session cookie the edge validates against the core's session store.
SESSION_COOKIE = 'ozma_session'
# A fault code (ABI 1.3): bounded, machine-readable, never user text.
FAULT_CODE = re.compile(r'[a-z0-9_.]{1,64}')
# The most node error body bytes the edge buffers to decide how to render a
# forwarded node error (revision 6); a larger body is not inspected.
FORWARD_INSPECT_BYTES = 64 * 1024
# A JSON number token on the wire is at most this many characters (sign, digits,
# fraction and exponent). Longer tokens make the frame invalid JSON (close).
MAX_NUMBER_CHARS = 1024
# Receipt digest version (revision 5). The digest never crosses the wire.
DIGEST_VERSION = 'v2'
# Worker reconnect backoff after a lost 1.1 connection (revision 5 defaults).
RECONNECT_INITIAL_MS = 50
RECONNECT_MAX_DELAY_MS = 2000
RECONNECT_GIVE_UP_MS = 60000
# Refused hellos the core answers on one connection before it closes it.
MAX_HELLO_ATTEMPTS = 4
# Liveness probe (ABI 1.1 lifecycle ping; health on a 1.0 connection).
PING_INTERVAL_MS = 10000
PING_TIMEOUT_MS = 5000
PING_MISSES = 2
# Largest WebSocket message without a route max_message_bytes, and the largest fragment.
WEBSOCKET_MESSAGE_BYTES = 32 * 1024
AUTH_METHODS = ('password', 'jwt', 'browser_session', 'node_credential', 'client_cert', 'wireguard',
                'share_grant', 'none')
MAX_FRAME_BYTES = 64 * 1024
INLINE_BODY_BYTES = 32 * 1024  # body_b64 maxLength in the wire schema
# Algorithm IDs, sizes, status and signing domains come from the crypto-suite
# registry (org.ozma.crypto-suite/1, spec/prose/core/crypto-suite.md).
CRYPTO_REGISTRY = ROOT / 'spec/crypto/algorithms-v1.json'
CRYPTO_SUITE_SCHEMA = ROOT / 'spec/schemas/core/crypto-suite-v1.schema.json'
CRYPTO_POLICY_SCHEMA = ROOT / 'spec/schemas/core/crypto-policy-v1.schema.json'
SIGNING_DOMAIN_ID = 'controller-capability'
COMPOSITE_DOMAIN = b'ozma-composite-signature-v1'
DEFAULT_POLICY = {'allowed': ['ml-dsa-65'], 'rule': {'kind': 'any'}}
# Deadline of an event that carries no timeout_ms.
EVENT_TIMEOUT_MS = 5000
# Default route timeout_ms; also the acknowledgement deadline of a stream frame.
ROUTE_TIMEOUT_MS = 30000
# Time a receiver keeps back from a deadline so its reply can still arrive.
REPLY_MARGIN_MS = 50
# How a conventional workload backend hands a worker its socket and launch handle.
ENV_SOCKET = 'OZMA_CAPABILITY_SOCKET'
ENV_LAUNCH_HANDLE = 'OZMA_CAPABILITY_LAUNCH_HANDLE'
# Capability-side lifecycle: phase -> (states it may arrive in, state after it).
LIFECYCLE = {
    'register': ({'bound'}, 'registered'),
    'health': ({'registered', 'serving', 'draining'}, None),
    'serve': ({'registered'}, 'serving'),
    'drain': ({'registered', 'serving'}, 'draining'),
    'unregister': ({'bound', 'registered', 'serving', 'draining'}, 'unregistered'),
    # ABI 1.1 liveness probe: any state after hello, no state change, no receipt.
    'ping': ({'bound', 'registered', 'serving', 'draining'}, None),
}
REQUEST_ID_CHARS = frozenset(b'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-')
REQUEST_KEYS = {'protocol_version', 'request_id', 'operation', 'payload'}
RESPONSE_KEYS = {'protocol_version', 'request_id', 'result'}
# Who may send each operation.
SENDERS = {
    'hello': {'capability'},
    'http': {'core'},
    'lifecycle': {'core'},
    'stream': {'core', 'capability'},
    'rpc': {'core', 'capability'},
    'event': {'core', 'capability'},
}

_wire = json.loads(WIRE_SCHEMA.read_text())
FAULTS = tuple(_wire['$defs']['fault']['enum'])
OPERATIONS = tuple(_wire['$defs']['request']['properties']['operation']['enum'])

# The one mapping from a fault to the status the core's HTTP edge returns.
HTTP_STATUS = {
    'invalid_request': 400,
    'denied': 403,
    'not_found': 404,
    'conflict': 409,
    'resource_exhausted': 429,
    'unsupported': 501,
    'backend_unavailable': 502,
    'unavailable': 503,
    'uncertain': 504,
}


class Fault(ValueError):
    """A typed failure answered with {"Err": fault}."""

    def __init__(self, fault, detail):
        assert fault in FAULTS, fault
        super().__init__(f'{fault}: {detail}')
        self.fault = fault


class Close(ValueError):
    """A frame that cannot be read as an envelope. The receiver closes the connection."""


class Discard(ValueError):
    """A request whose request_id is invalid. It cannot be answered, so the
    receiver drops it without a reply and without running it."""


def http_status(fault):
    return HTTP_STATUS[fault]


def _validator(schema, name=None):
    if name is None:
        return Draft202012Validator(schema)
    return Draft202012Validator({'$defs': schema['$defs'], '$ref': f'#/$defs/{name}'})


_manifest_validator = _validator(json.loads(MANIFEST_SCHEMA.read_text()))
_frame_validator = _validator(_wire)
_results = {name: _validator(_wire, name) for name in ('helloResult', 'httpResult', 'healthResult', 'ack')}


# Canonical JSON (RFC 8785): sorted keys, no whitespace, ECMAScript numbers.

def _number(value):
    if isinstance(value, bool):
        raise ValueError('bool is not a number')
    if isinstance(value, int) and abs(value) <= 2 ** 53 - 1:
        return str(value)
    # RFC 8785 numbers are IEEE 754 doubles; a larger integer is written as its double.
    try:
        value = float(value)
    except OverflowError:
        raise ValueError('number outside the double range') from None
    if value != value or value in (float('inf'), float('-inf')):
        raise ValueError('non-finite number')
    if value == 0:
        return '0'
    sign = '-' if value < 0 else ''
    _, digits, exponent = Decimal(repr(abs(value))).normalize().as_tuple()
    digits = ''.join(map(str, digits))
    k, n = len(digits), len(digits) + exponent
    if k <= n <= 21:
        text = digits + '0' * (n - k)
    elif 0 < n <= 21:
        text = digits[:n] + '.' + digits[n:]
    elif -6 < n <= 0:
        text = '0.' + '0' * -n + digits
    else:
        e = n - 1
        text = digits[0] + ('.' + digits[1:] if k > 1 else '') + 'e' + ('+' if e > 0 else '-') + str(abs(e))
    return sign + text


def _utf16_key(item):
    """RFC 8785 sorts member names by their UTF-16 code units, not by code points:
    U+10000 (D800 DC00) sorts before U+FFFF."""
    return item[0].encode('utf-16-be', 'surrogatepass')


def _canonical(value, number=_number):
    if isinstance(value, dict):
        items = sorted(value.items(), key=_utf16_key)
        return '{' + ','.join(json.dumps(k, ensure_ascii=False) + ':' + _canonical(v, number) for k, v in items) + '}'
    if isinstance(value, list):
        return '[' + ','.join(_canonical(v, number) for v in value) + ']'
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    return number(value)


def canonical(value):
    """RFC 8785. Used for manifest signing; lossy for numbers outside the double."""
    return _canonical(value).encode('utf-8')


# Exact canonical JSON (revision 5): RFC 8785 except numbers, which keep their
# exact value and their token class. An integer token (no fraction, no exponent)
# is written as its decimal digits, -0 as 0. Any other number token is written
# in normalised scientific form: sign, significand without leading or trailing
# zeros (d or d.ddd), 'e', the exponent in decimal with '-' only when negative;
# zero as 0e0. So 1 and 1.0 differ, 1.0, 1.00 and 10e-1 are the same (1e0),
# and 9007199254740993 stays 9007199254740993.

def _exact_number(value):
    if isinstance(value, bool):
        raise ValueError('bool is not a number')
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float('inf'), float('-inf')):
            raise ValueError('non-finite number')
        # A float did not come from the wire (strict_loads gives Decimal); use its
        # shortest round-trip text as the token.
        value = Decimal(repr(value))
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f'not a JSON number: {value!r}')
    sign, digits, exponent = value.as_tuple()
    digits = list(digits)
    while len(digits) > 1 and digits[0] == 0:
        digits.pop(0)
    if digits == [0]:
        return '0e0'
    while digits[-1] == 0:
        digits.pop()
        exponent += 1
    e = exponent + len(digits) - 1
    text = str(digits[0]) + ('.' + ''.join(map(str, digits[1:])) if len(digits) > 1 else '')
    return ('-' if sign else '') + text + 'e' + str(e)


def canonical_exact(value):
    """Exact canonical JSON, the form of receipt digest v2."""
    return _canonical(value, _exact_number).encode('utf-8')


def exact_in_v1(value):
    """Whether RFC 8785 writes every number in value exactly as the receiver saw it:
    only integer tokens within +-(2^53 - 1). A receipt recorded under digest v1
    replays only a retry for which this holds."""
    if isinstance(value, dict):
        return all(exact_in_v1(v) for v in value.values())
    if isinstance(value, list):
        return all(exact_in_v1(v) for v in value)
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return True
    return isinstance(value, int) and abs(value) <= 2 ** 53 - 1


# Crypto suite: registry, signing domain and policy (spec/prose/core/crypto-suite.md).

CRYPTO = json.loads(CRYPTO_REGISTRY.read_text())
ALGORITHMS = {entry['id']: entry for entry in CRYPTO['algorithms']}
ALIASES = {alias: entry['id'] for entry in CRYPTO['algorithms'] for alias in entry.get('aliases', [])}


def _signing_format(domain_id):
    """The current (non-legacy) format of a signing domain in the registry."""
    domain = next(d for d in CRYPTO['signing_domains'] if d['id'] == domain_id)
    (fmt,) = [f for f in domain['formats'] if not f.get('legacy')]
    return fmt


SIGNING_FORMAT = _signing_format(SIGNING_DOMAIN_ID)
assert SIGNING_FORMAT['framing'] == 'algorithm-id-v1', SIGNING_FORMAT
(SIGNING_DOMAIN,) = (d.encode('ascii') for d in SIGNING_FORMAT['domains'])


def _policy_validator():
    from referencing import Registry, Resource
    suite = json.loads(CRYPTO_SUITE_SCHEMA.read_text())
    policy = json.loads(CRYPTO_POLICY_SCHEMA.read_text())
    registry = Registry().with_resources([(s['$id'], Resource.from_contents(s)) for s in (suite, policy)])
    return Draft202012Validator(policy, registry=registry)


_crypto_policy_validator = _policy_validator()


def _now(now):
    return int(time.time()) if now is None else now


def status_at(entry, now):
    """Registry status at Unix time now: the last transition that has begun, else status."""
    status = entry['status']
    for transition in entry.get('transitions', []):
        if transition['from'] <= now:
            status = transition['status']
    return status


class PolicyError(ValueError):
    """A crypto policy document that cannot be loaded."""


class RuleNotMet(ValueError):
    """The signature set does not meet the policy rule. ignored maps entry index to reason."""

    def __init__(self, message, ignored):
        super().__init__(message)
        self.ignored = ignored


def load_policy(doc, now=None):
    """Load an org.ozma.crypto-policy/1 document for the controller-capability domain.

    Schema first, then the registry cross-checks of crypto-suite.md: canonical
    registered IDs only, nothing forbidden at now in allowed, allowed and
    forbidden disjoint, well-formed windows, legacy opt-ins only for allowed
    algorithms the registry deprecates, and a satisfiable rule.
    """
    now = _now(now)
    errors = sorted(_crypto_policy_validator.iter_errors(doc), key=lambda e: list(e.absolute_path))
    if errors:
        raise PolicyError(f'crypto policy: {errors[0].message}')
    if doc.get('domain', SIGNING_DOMAIN_ID) != SIGNING_DOMAIN_ID:
        raise PolicyError(f'crypto policy is scoped to signing domain {doc["domain"]}, not {SIGNING_DOMAIN_ID}')

    def canonical_id(name):
        if name in ALIASES:
            raise PolicyError(f'crypto policy names alias {name}; use {ALIASES[name]}')
        if name not in ALGORITHMS:
            raise PolicyError(f'crypto policy names unregistered algorithm {name}')
        return name

    allowed = [canonical_id(a) for a in doc['allowed']]
    for a in allowed:
        if status_at(ALGORITHMS[a], now) == 'forbidden':
            raise PolicyError(f'crypto policy allows forbidden algorithm {a}')
    forbidden = {canonical_id(a) for a in doc.get('forbidden', [])}
    if forbidden & set(allowed):
        raise PolicyError(f'crypto policy both allows and forbids {", ".join(sorted(forbidden & set(allowed)))}')
    windows = {}
    for window in doc.get('windows', []):
        a = canonical_id(window['algorithm'])
        if a in windows or window.get('not_before', 0) >= window.get('not_after', float('inf')):
            raise PolicyError(f'crypto policy has a bad window for {a}')
        windows[a] = window
    legacy = {}
    for opt in doc.get('legacy', []):
        a = canonical_id(opt['algorithm'])
        entry = ALGORITHMS[a]
        deprecable = entry['status'] == 'deprecated' or any(t['status'] == 'deprecated'
                                                             for t in entry.get('transitions', []))
        if a not in allowed or not deprecable or a in legacy:
            raise PolicyError(f'crypto policy has a bad legacy opt-in for {a}')
        legacy[a] = opt
    rule = doc.get('rule', {'kind': 'any'})
    signing = [a for a in allowed if ALGORITHMS[a]['purpose'] == 'signature']
    if rule['kind'] == 'all-of':
        for a in rule['algorithms']:
            if canonical_id(a) not in signing:
                raise PolicyError(f'crypto policy rule all-of names {a}, which is not an allowed signature algorithm')
    if rule['kind'] == 'hybrid-required':
        classes = {ALGORITHMS[a]['class'] for a in signing}
        if 'hybrid' not in classes and not {'classical', 'post-quantum'} <= classes:
            raise PolicyError('crypto policy rule hybrid-required cannot be met by its allowed algorithms')
    return {'allowed': allowed, 'forbidden': forbidden, 'windows': windows, 'legacy': legacy, 'rule': rule}


def unusable(policy, algorithm, now):
    """Why a signature algorithm does not count under a loaded policy at now, or None."""
    entry = ALGORITHMS.get(algorithm)
    if entry is None:
        return 'unknown-algorithm'
    if entry['purpose'] != 'signature':
        return 'wrong-purpose'
    status = status_at(entry, now)
    if status == 'forbidden' or algorithm in policy['forbidden']:
        return 'forbidden'
    if algorithm not in policy['allowed']:
        return 'not-allowed'
    window = policy['windows'].get(algorithm)
    if window and not window.get('not_before', 0) <= now < window.get('not_after', float('inf')):
        return 'outside-window'
    legacy = policy['legacy'].get(algorithm)
    if status == 'deprecated' and not (legacy and now < legacy['not_after']):
        return 'deprecated'
    return None


# Manifests.

def _lp(data):
    return struct.pack('>I', len(data)) + data


def signing_message(doc, signature):
    """Bytes one signature covers, in the controller-capability signing domain's
    algorithm-id-v1 framing: domain, 0x00, lp(algorithm ID), lp(key ID), canonical manifest.

    The algorithm ID is inside the signed bytes, so a signature cannot be
    relabelled as another algorithm. Each signature covers only the manifest,
    not the other signatures.
    """
    return (SIGNING_DOMAIN + b'\0' + _lp(signature['algorithm'].encode('ascii'))
            + _lp(signature['key_id'].encode('ascii')) + canonical(doc['manifest']))


def components(algorithm):
    """Registry entries a signature algorithm is computed with, in encoding order."""
    entry = ALGORITHMS[algorithm]
    if entry['class'] == 'hybrid':
        assert entry['construction'] == 'ozma-composite-v1', algorithm
        return [ALGORITHMS[c] for c in entry['components']]
    return [entry]


def composite_message(algorithm, message):
    """What each component of an ozma-composite-v1 signature signs:
    "ozma-composite-signature-v1" || 0x00 || lp(composite ID) || M. A component
    lifted out of the composite therefore does not verify stand-alone over M."""
    return COMPOSITE_DOMAIN + b'\0' + _lp(algorithm.encode('ascii')) + message


def _primitive(algorithm):
    """(private key from seed, public key from bytes) for an implemented single algorithm."""
    from cryptography.hazmat.primitives.asymmetric import ed25519, mldsa
    return {
        'ml-dsa-44': (mldsa.MLDSA44PrivateKey.from_seed_bytes, mldsa.MLDSA44PublicKey.from_public_bytes),
        'ml-dsa-65': (mldsa.MLDSA65PrivateKey.from_seed_bytes, mldsa.MLDSA65PublicKey.from_public_bytes),
        'ml-dsa-87': (mldsa.MLDSA87PrivateKey.from_seed_bytes, mldsa.MLDSA87PublicKey.from_public_bytes),
        'ed25519': (ed25519.Ed25519PrivateKey.from_private_bytes, ed25519.Ed25519PublicKey.from_public_bytes),
    }[algorithm]


PRIMITIVES = frozenset({'ml-dsa-44', 'ml-dsa-65', 'ml-dsa-87', 'ed25519'})
# Signature algorithms this reference can verify; other registered ones are unavailable and do not count.
IMPLEMENTED = frozenset(a for a, e in ALGORITHMS.items()
                        if e['purpose'] == 'signature' and all(c['id'] in PRIMITIVES for c in components(a)))


def verify_message(algorithm, public_key, message, signature):
    """Verify a registry algorithm's signature over message. Sizes come from the
    registry; a composite verifies every component over composite_message."""
    from cryptography.exceptions import InvalidSignature
    entry = ALGORITHMS[algorithm]
    if len(public_key) != entry['sizes']['public_key'] or len(signature) != entry['sizes']['signature']:
        return False
    parts = components(algorithm)
    if len(parts) > 1:
        message = composite_message(algorithm, message)
    for part in parts:
        key_size, sig_size = part['sizes']['public_key'], part['sizes']['signature']
        key, public_key = public_key[:key_size], public_key[key_size:]
        sig, signature = signature[:sig_size], signature[sig_size:]
        try:
            _primitive(part['id'])[1](key).verify(sig, message)
        except (InvalidSignature, ValueError):
            return False
    return True


def sign_message(algorithm, seeds, message):
    """Sign with one seed per component. Test tooling only."""
    parts = components(algorithm)
    if len(parts) > 1:
        message = composite_message(algorithm, message)
    return b''.join(_primitive(part['id'])[0](seed).sign(message) for part, seed in zip(parts, seeds, strict=True))


def crypto_verify(doc, signature, public_key):
    """Verify one manifest signature. Needs the optional `cryptography` package with ML-DSA."""
    return verify_message(signature['algorithm'], public_key, signing_message(doc, signature),
                          bytes.fromhex(signature['signature']))


def sign(doc, algorithm, key_id, seeds):
    """Append a signature made from key seeds, one per composite part. Test tooling only."""
    signature = {'algorithm': algorithm, 'key_id': key_id, 'signature': ''}
    signature['signature'] = sign_message(algorithm, seeds, signing_message(doc, signature)).hex()
    doc['signatures'].append(signature)
    return doc


def public_key(algorithm, seeds):
    from cryptography.hazmat.primitives import serialization
    raw = serialization.Encoding.Raw, serialization.PublicFormat.Raw
    return b''.join(_primitive(part['id'])[0](seed).public_key().public_bytes(*raw)
                    for part, seed in zip(components(algorithm), seeds, strict=True))


def check_signatures(doc):
    """Signature set rules that reject the whole set whatever the policy:
    a repeated (algorithm, key_id), an alias spelling, a registered algorithm
    that is not a signature algorithm, and a length other than the registered
    size. An unknown algorithm ID is not an error here; it is ignored."""
    seen = set()
    for signature in doc['signatures']:
        algorithm = signature['algorithm']
        key = (algorithm, signature['key_id'])
        if key in seen:
            raise ValueError(f'duplicate signature {key[0]} {key[1]}')
        seen.add(key)
        if algorithm in ALIASES:
            raise ValueError(f'signature algorithm {algorithm} is an alias of {ALIASES[algorithm]}; '
                             'signature sets use canonical IDs')
        entry = ALGORITHMS.get(algorithm)
        if entry is None:
            continue
        if entry['purpose'] != 'signature':
            raise ValueError(f'{algorithm} is not a signature algorithm')
        size = entry['sizes']['signature']
        if len(signature['signature']) != 2 * size:
            raise ValueError(f'{algorithm} signature must be {size} bytes')


def shape_verify(doc, signature, public_key):
    """Stand-in when no crypto library is present: trusts any well-formed signature."""
    return True


def _trust_record(record):
    return {'public_key': record} if isinstance(record, (bytes, bytearray)) else record


def evaluate_signatures(doc, trust, policy=DEFAULT_POLICY, verify=shape_verify, now=None, available=IMPLEMENTED):
    """Evaluate the signature set under a crypto policy at Unix time now.

    Returns (counted signatures, {index: reason} for ignored ones) or raises
    ValueError. trust maps (algorithm, key_id) to public key bytes or to
    {public_key, not_before?, not_after?}: a key is trusted for one algorithm.

    1. Reject the set: shape errors (verify_manifest), or an algorithm that is
       forbidden by the registry at now or by the policy.
    2. Ignore an entry: unknown algorithm, not allowed, outside its window,
       deprecated without a current legacy opt-in, unavailable here, key not
       trusted for that algorithm or outside its validity, or not verifying.
    3. Apply the rule: any, all, threshold, all-of or hybrid-required.
    """
    now = _now(now)
    verify_manifest(doc)
    loaded = load_policy(policy, now)
    for signature in doc['signatures']:
        if unusable(loaded, signature['algorithm'], now) == 'forbidden':
            raise ValueError(f'forbidden signature algorithm {signature["algorithm"]}')
    counted, ignored = [], {}
    for index, signature in enumerate(doc['signatures']):
        algorithm = signature['algorithm']
        reason = unusable(loaded, algorithm, now)
        if reason is None and SIGNING_FORMAT.get('algorithms') and algorithm not in SIGNING_FORMAT['algorithms']:
            reason = 'format-algorithm'
        if reason is None and algorithm not in available:
            reason = 'unavailable'
        if reason is None:
            record = trust.get((algorithm, signature['key_id']))
            if record is None:
                reason = 'unknown-key'
            else:
                record = _trust_record(record)
                if not record.get('not_before', 0) <= now < record.get('not_after', float('inf')):
                    reason = 'key-not-valid'
                elif not verify(doc, signature, bytes(record['public_key'])):
                    reason = 'invalid-signature'
        if reason is None:
            counted.append(signature)
        else:
            ignored[index] = reason
    rule = loaded['rule']
    algorithms = {s['algorithm'] for s in counted}
    classes = {ALGORITHMS[a]['class'] for a in algorithms}
    ok = {
        'any': lambda: bool(counted),
        'all': lambda: bool(counted) and not ignored,
        'threshold': lambda: len(counted) >= rule['count'],
        'all-of': lambda: set(rule['algorithms']) <= algorithms,
        'hybrid-required': lambda: 'hybrid' in classes or {'classical', 'post-quantum'} <= classes,
    }[rule['kind']]()
    if not ok:
        have = sorted(algorithms) or ['none']
        raise RuleNotMet(f'signature policy {rule["kind"]} not met by {", ".join(have)}', ignored)
    return counted, ignored


def admit(doc, trust, policy=DEFAULT_POLICY, verify=shape_verify, now=None, available=IMPLEMENTED):
    """Apply a verifier's crypto policy (see evaluate_signatures). Returns the counted signatures."""
    return evaluate_signatures(doc, trust, policy, verify, now, available)[0]


# Routes are path templates. A segment is static text, a {name} parameter
# that matches one non-empty raw segment, or, last only, a {name:path} tail
# that matches one or more non-empty raw segments.

SCOPE_RANK = {'read': 1, 'write': 2, 'admin': 3}
SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS'})
ALL_METHODS = frozenset({'GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'})
DEFAULT_ROUTE_POLICY = {'unauthenticated': {}}
_RANK = {'static': 2, 'param': 1, 'tail': 0}


def template(path):
    """[(kind, value)] for a path template: ('static', text), ('param', name) or ('tail', name)."""
    out = []
    for segment in path.split('/')[1:]:
        if segment.startswith('{') and segment.endswith(':path}'):
            out.append(('tail', segment[1:-6]))
        elif segment.startswith('{'):
            out.append(('param', segment[1:-1]))
        else:
            out.append(('static', segment))
    return out


def shape(path):
    """Template with parameter names dropped. Two templates of one shape match the same paths."""
    return tuple((kind, value if kind == 'static' else None) for kind, value in template(path))


def precedence(path):
    """Sort key: at the first differing segment a static beats a parameter, which beats a tail."""
    return tuple(_RANK[kind] for kind, _ in template(path))


def _slash(tokens):
    """(ends in a trailing slash, tokens without it). The root template '/' is one empty segment."""
    if tokens and tokens[-1] == ('static', ''):
        return True, tokens[:-1]
    return False, tokens


def match(path, raw_path):
    """Parameters of raw_path under the template path, or None. Raw segments are not decoded.

    A template ending in '/' (ABI 1.1, including the root '/') matches only a raw
    path ending in '/', and a template without one only a path without one. An
    empty segment anywhere else matches nothing.
    """
    have = raw_path.split('?')[0].split('/')[1:]
    want_slash, tokens = _slash(template(path))
    have_slash = have[-1] == ''
    if want_slash != have_slash:
        return None
    if have_slash:
        have = have[:-1]
    params = {}
    for i, (kind, value) in enumerate(tokens):
        if kind == 'tail':
            rest = have[i:]
            if not rest or not all(rest):
                return None
            params[value] = '/'.join(rest)
            return params
        if i >= len(have):
            return None
        if kind == 'static' and have[i] != value:
            return None
        if kind == 'param':
            if not have[i]:
                return None
            params[value] = have[i]
    return params if len(have) == len(tokens) else None


def _overlap(a, b):
    if a and a[0][0] == 'tail':
        return bool(b)
    if b and b[0][0] == 'tail':
        return bool(a)
    if not a or not b:
        return not a and not b
    (ka, va), (kb, vb) = a[0], b[0]
    if ka == kb == 'static' and va != vb:
        return False
    return _overlap(a[1:], b[1:])


def overlaps(p, q):
    """Whether some concrete path matches both templates, ignoring precedence."""
    (slash_p, a), (slash_q, b) = _slash(template(p)), _slash(template(q))
    return slash_p == slash_q and _overlap(a, b)


def methods_of(route):
    return set(route.get('methods') or ALL_METHODS)


def route_conflict(a, b):
    """Two routes conflict when precedence cannot separate them: same shape, a common
    method and the same kind. An http and a websocket route may share a template
    (ABI 1.1); the edge picks by whether the request is an upgrade. Core reserved
    routes have no kind and reserve both."""
    return (shape(a['path']) == shape(b['path']) and bool(methods_of(a) & methods_of(b))
            and a.get('kind') == b.get('kind'))


def core_conflict(core_route, route):
    """A capability route against a core route. A core tail reserves its whole subtree for
    its methods, paths with a trailing slash included, so a more specific capability
    template inside it still conflicts."""
    if not methods_of(core_route) & methods_of(route):
        return False
    if template(core_route['path'])[-1][0] == 'tail':
        return overlaps(core_route['path'], route['path']) or overlaps(core_route['path'] + '/', route['path'])
    return shape(core_route['path']) == shape(route['path'])


def satisfies(scopes, required):
    """admin includes write, which includes read. scopes is the granted set the core sent.

    Scope values are exactly read, write and admin (the schemas reject any
    other); satisfies is not defined for other values and refuses them.
    """
    unknown = sorted({*scopes, required} - set(SCOPE_RANK))
    if unknown:
        raise ValueError(f'unknown scope {", ".join(unknown)}')
    return any(SCOPE_RANK[s] >= SCOPE_RANK[required] for s in scopes)


def unauthenticated_write(route):
    """An auth none route that is a WebSocket or lists a method other than GET, HEAD, OPTIONS."""
    return route['kind'] == 'websocket' or bool(set(route['methods']) - SAFE_METHODS)


def route_class(route):
    """read, write or admin: the scope, or for an auth none route the class its methods give."""
    if route.get('auth') == 'none':
        return 'write' if unauthenticated_write(route) else 'read'
    return route['scope']


def topic_matches(pattern, topic):
    """A subscription ending in .* matches one or more further segments; others match exactly."""
    if pattern.endswith('.*'):
        return topic.startswith(pattern[:-1]) and len(topic) > len(pattern) - 1
    return pattern == topic


def subscribed(manifest, topic, major):
    return any(t['major'] == major and topic_matches(t['topic'], topic) for t in manifest['events']['subscribe'])


def subscribers(docs, topic, major):
    """Capabilities a concrete topic is delivered to, once each."""
    return [d['manifest']['id'] for d in docs if subscribed(d['manifest'], topic, major)]


def requirement(manifest, contract, major):
    return next((r for r in manifest['requires'] if (r['contract'], r['major']) == (contract, major)), None)


def check_call(manifest, payload):
    """A capability's rpc must name a required contract and, if the requirement lists
    methods, one of those methods."""
    r = requirement(manifest, payload['contract'], payload['major'])
    if r is None:
        raise Fault('denied', f'{manifest["id"]} does not require {payload["contract"]}/{payload["major"]}')
    if 'methods' in r and payload['method'] not in r['methods']:
        raise Fault('denied', f'{payload["method"]} is not in requires methods of {payload["contract"]}')


def check_route_policy(manifest, policy=DEFAULT_ROUTE_POLICY):
    """Local policy for auth none routes: the capability must be listed, and each
    unauthenticated write route must be listed by ID."""
    allowed = policy.get('unauthenticated', {}).get(manifest['id'])
    for route in manifest['routes']:
        if route.get('auth') != 'none':
            continue
        if allowed is None:
            raise ValueError(f'{manifest["id"]}: unauthenticated route {route["id"]} is not allowed by local policy')
        if unauthenticated_write(route) and route['id'] not in allowed.get('write_routes', []):
            raise ValueError(f'{manifest["id"]}: unauthenticated write route {route["id"]} '
                             'is not listed by local policy')
    if manifest['contract']['minor'] >= 1:
        # Revision 4: route principals and client_cert replace the core-local listings
        # for 1.1 manifests. They stay a transitional core-local policy for 1.0 manifests.
        ids = {r['id'] for r in manifest['routes']}
        for key, field in (('node_credentials', 'principals'), ('client_certificates', 'client_cert')):
            listed = set(policy.get(key, {}).get(manifest['id'], [])) & ids
            if listed:
                raise ValueError(f'{manifest["id"]}: local policy {key} lists {", ".join(sorted(listed))}; '
                                 f'an ABI 1.1 manifest declares route {field} instead')
    listed = set(policy.get('credential_routes', {}).get(manifest['id'], []))
    for route in manifest['routes']:
        if 'credential' in route and route['id'] not in listed:
            raise ValueError(f'{manifest["id"]}: credential route {route["id"]} is not listed by local policy '
                             'credential_routes')
    # Revision 7: a browser_session optional route must be listed by ID. For a 1.4
    # manifest a listing must name such a route; for older manifests the listing is
    # the inert interim form (EDGE-BROWSER-SESSION-OPTIONAL): the edge forwards no
    # principal on a route without the field.
    listed = set(policy.get('browser_session_optional', {}).get(manifest['id'], []))
    for route in manifest['routes']:
        if optional_session(route) and route['id'] not in listed:
            raise ValueError(f'{manifest["id"]}: browser_session optional route {route["id"]} is not listed by '
                             'local policy browser_session_optional')
    if manifest['contract']['minor'] >= 4:
        fields = {r['id'] for r in manifest['routes'] if optional_session(r)}
        if stray := listed - fields:
            raise ValueError(f'{manifest["id"]}: local policy browser_session_optional lists '
                             f'{", ".join(sorted(stray))}; an ABI 1.4 manifest declares route browser_session instead')
    if 'egress_profiles' in policy:
        for lease in manifest['resources']:
            if lease['kind'] == 'network':
                resolve_egress(manifest, lease, policy)
    leases = set(policy.get('host_leases', {}).get(manifest['id'], []))
    for lease in manifest['resources']:
        if lease['kind'] in HOST_LEASE_KINDS and lease['id'] not in leases:
            raise ValueError(f'{manifest["id"]}: {lease["kind"]} lease {lease["id"]} is not admitted by local policy')
    patterns = policy.get('host_routes', {}).get(manifest['id'], [])
    for claim in manifest.get('host_routes', []):
        if not any(host_within(claim['host'], p) for p in patterns):
            raise ValueError(f'{manifest["id"]}: host route {claim["id"]} claims {claim["host"]}, '
                             'which local policy does not allow')


# ABI 1.2 additions to the manifest (revision 5).

def abi12_manifest_features(manifest):
    """The ABI 1.2 fields a manifest uses: route credential and forward, egress ranges."""
    used = []
    for route in manifest['routes']:
        for field in ('credential', 'forward'):
            if field in route:
                used.append(f'route {route["id"]} {field}')
    for lease in manifest['resources']:
        if 'cidr' in lease.get('egress', {}):
            used.append(f'lease {lease["id"]} egress range')
    return used


def abi13_manifest_features(manifest):
    """The ABI 1.3 manifest fields a manifest uses (revision 6): route forward.pass_typed."""
    return [f'route {route["id"]} forward pass_typed' for route in manifest['routes']
            if 'pass_typed' in route.get('forward', {})]


def abi14_manifest_features(manifest):
    """The ABI 1.4 manifest fields a manifest uses (revision 7): route browser_session."""
    return [f'route {route["id"]} browser_session' for route in manifest['routes'] if 'browser_session' in route]


def abi15_manifest_features(manifest):
    """The ABI 1.5 manifest fields a manifest uses (revision 8): route
    forward.content_types and objects."""
    used = [f'route {route["id"]} forward content_types' for route in manifest['routes']
            if 'content_types' in route.get('forward', {})]
    if 'objects' in manifest:
        used.append('objects')
    return used


def check_objects(capability, objects):
    """manifest objects (ABI 1.5, revision 8 *Object permissions*): 1 to 32 object
    types, each named once, with 1 to 16 distinct actions; read is required, since
    lists are filtered by it."""
    where = f'{capability}: objects'
    if not 1 <= len(objects) <= MAX_OBJECT_TYPES:
        raise ValueError(f'{where} must declare 1 to {MAX_OBJECT_TYPES} object types')
    seen = set()
    for obj in objects:
        kind, actions = obj['type'], obj['actions']
        if not OBJECT_TYPE.fullmatch(kind):
            raise ValueError(f'{where} type {kind!r} is not an object type name')
        if kind in seen:
            raise ValueError(f'{where} type {kind} is declared twice')
        seen.add(kind)
        if not 1 <= len(actions) <= MAX_OBJECT_ACTIONS or len(set(actions)) != len(actions):
            raise ValueError(f'{where} type {kind} needs 1 to {MAX_OBJECT_ACTIONS} distinct actions')
        for action in actions:
            if not OBJECT_ACTION.fullmatch(action):
                raise ValueError(f'{where} type {kind} action {action!r} is not an action name')
        if 'read' not in actions:
            raise ValueError(f'{where} type {kind} must have the read action')


def optional_session(route):
    """Whether the edge takes an optional browser session on route (ABI 1.4)."""
    return route.get('browser_session') == 'optional'


def check_optional_session(capability, route):
    """route browser_session (ABI 1.4): only optional, only on auth none http routes
    whose methods are all safe (GET, HEAD, OPTIONS). A browser sends the cookie
    cross-site, and these routes have no Origin check, so a write method or a
    WebSocket upgrade would act for the user on a forged request."""
    where = f'{capability}: route {route["id"]} browser_session'
    if route['browser_session'] != 'optional':
        raise ValueError(f'{where} must be optional')
    if route.get('auth') != 'none':
        raise ValueError(f'{where} needs auth none; an authenticated route uses local policy browser_session')
    if route['kind'] != 'http':
        raise ValueError(f'{where} is for http routes')
    if set(route['methods']) - SAFE_METHODS:
        raise ValueError(f'{where} allows only GET, HEAD and OPTIONS')


# Header names that can never be a credential source: the controller's own
# credentials and edge-owned headers. authorization is a source only on auth
# none routes, where the edge authenticates nothing with it.
CREDENTIAL_SOURCE_FORBIDDEN = frozenset({'cookie', 'proxy-authorization', 'x-ozma-client-cert', 'host',
                                         'content-length', 'content-type', 'connection', 'keep-alive',
                                         'proxy-connection', 'te', 'trailer', 'transfer-encoding', 'upgrade'})


def check_credential_route(capability, route):
    """A route credential (ABI 1.2) must not be a credential the edge itself
    consumes: authorization only on auth none routes, the WebSocket token query
    parameter only on auth none websocket routes, never cookies or edge-owned
    headers. Source names are unique; header names are lowercase."""
    seen = set()
    for source in route['credential']['sources']:
        name = source['name']
        where = f'{capability}: route {route["id"]} credential source {source["in"]} {name}'
        if (source['in'], name) in seen:
            raise ValueError(f'{where} is repeated')
        seen.add((source['in'], name))
        if source['in'] == 'header':
            if name != name.lower():
                raise ValueError(f'{where} must be lowercase')
            if name in CREDENTIAL_SOURCE_FORBIDDEN or name.startswith('ozma-'):
                raise ValueError(f'{where} is not a credential source')
            if name == 'authorization' and route.get('auth', 'required') != 'none':
                raise ValueError(f'{where}: the edge authenticates the principal with authorization; '
                                 'only an auth none route may take it as a credential')
        elif name == 'token' and route['kind'] == 'websocket' and route.get('auth', 'required') != 'none':
            raise ValueError(f'{where}: the edge authenticates the upgrade with ?token=')


FORWARD_HEADERS_DEFAULT = ('content-type', 'cache-control', 'etag', 'last-modified', 'content-range',
                           'accept-ranges', 'content-disposition')
# Never kept from a node response or added by forward.headers.
FORWARD_HEADERS_FORBIDDEN = frozenset({'set-cookie', 'www-authenticate', 'proxy-authenticate', 'content-length',
                                       'authorization', 'cookie', 'proxy-authorization'}) | frozenset(
    {'connection', 'keep-alive', 'proxy-connection', 'te', 'trailer', 'transfer-encoding', 'upgrade'})


def _forward_header_forbidden(name):
    return name in FORWARD_HEADERS_FORBIDDEN or name.startswith('ozma-') or name.startswith('access-control-')


def check_forward_policy(capability, route):
    """route forward (ABI 1.2): only on http routes; keep and add never name a
    credential, cookie, authentication challenge, hop-by-hop, ozma- or CORS header.
    pass_typed (ABI 1.3) only with errors map; it never lists 401 or 403, which the
    edge always maps; ranges ascend; pattern only on a string property."""
    where = f'{capability}: route {route["id"]} forward'
    if route['kind'] != 'http':
        raise ValueError(f'{where} is for http routes')
    forward = route['forward']
    headers = forward.get('headers', {})
    for name in list(headers.get('keep', [])) + list(headers.get('add', {})):
        if _forward_header_forbidden(name):
            raise ValueError(f'{where} header {name} is not allowed')
    if 'content_types' in forward:
        # Revision 8 (ABI 1.5): the edge sets the content type from this list, so
        # headers.add may not fix one, and x-content-type-options is the edge's.
        types = forward['content_types']
        if not types or len(types) > 16 or len(set(types)) != len(types):
            raise ValueError(f'{where} content_types must be 1 to 16 distinct media types')
        for media_type in types:
            if not isinstance(media_type, str) or not MEDIA_TYPE.fullmatch(media_type):
                raise ValueError(f'{where} content_types {media_type!r} is not a lowercase type/subtype '
                                 'without parameters')
        for name in ('content-type', 'x-content-type-options'):
            if name in headers.get('add', {}):
                raise ValueError(f'{where} content_types sets {name}; headers.add may not')
    if 'pass_typed' not in forward:
        return
    if forward.get('errors', 'map') != 'map':
        raise ValueError(f'{where} pass_typed needs errors map; relay passes every node error')
    for i, matcher in enumerate(forward['pass_typed']):
        for status in matcher['status']:
            if isinstance(status, int) and status in NODE_CREDENTIAL_STATUSES:
                raise ValueError(f'{where} pass_typed {i} lists {status}: a node 401 or 403 is never passed')
            if isinstance(status, dict) and status['from'] > status['to']:
                raise ValueError(f'{where} pass_typed {i} range {status["from"]}-{status["to"]} is empty')
        body = matcher['body']
        for name, prop in body.get('properties', {}).items():
            if 'pattern' in prop and prop.get('type') != 'string':
                raise ValueError(f'{where} pass_typed {i} property {name}: pattern needs type string')
            for value in ([prop['const']] if 'const' in prop else []) + prop.get('enum', []):
                if 'type' in prop and not _json_type_is(value, prop['type']):
                    raise ValueError(f'{where} pass_typed {i} property {name}: '
                                     f'{json.dumps(value)} is not of type {prop["type"]}')


# Statuses the edge never passes from a node: the client would take them for its
# own credential failure (revision 5).
NODE_CREDENTIAL_STATUSES = frozenset({401, 403})


def _json_type_is(value, name):
    """JSON Schema type test for one of the subset's types."""
    if name == 'integer':  # JSON Schema: any number with a zero fractional part, 1.0 included
        if isinstance(value, Decimal):
            return value == value.to_integral_value()
        if isinstance(value, float):
            return value.is_integer()
        return isinstance(value, int) and not isinstance(value, bool)
    if name == 'number':
        return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)
    if name == 'object':
        return isinstance(value, dict)
    return {'string': str, 'boolean': bool, 'null': type(None), 'array': list}[name] is type(value)


def _prefixes(pattern):
    """The literal prefixes of a pass_typed pattern: ^lit or ^(lit|lit...), where a
    literal is [A-Za-z0-9_-] characters and \\. for a dot. The pattern is ECMA-262
    under JSON Schema's unanchored search, so with the leading ^ it is a prefix test,
    which an edge can evaluate without a regular-expression engine."""
    body = pattern[1:]
    if body.startswith('('):
        body = body[1:-1]
    return [alt.replace('\\.', '.') for alt in body.split('|')]


def typed_match(schema, value):
    """Evaluate a pass_typed body predicate, the JSON Schema subset of revision 6:
    type object at the root, required names, and per property one level of type,
    const, enum and a literal-prefix pattern. Every keyword means what JSON Schema
    2020-12 says, so a JSON Schema validator gives the same answer."""
    if not isinstance(value, dict):
        return False
    if any(name not in value for name in schema['required']):
        return False
    for name, prop in schema.get('properties', {}).items():
        if name not in value:
            continue
        v = value[name]
        if 'type' in prop and not _json_type_is(v, prop['type']):
            return False
        if 'const' in prop and not _json_equal(v, prop['const']):
            return False
        if 'enum' in prop and not any(_json_equal(v, e) for e in prop['enum']):
            return False
        if 'pattern' in prop and isinstance(v, str) and not any(v.startswith(x) for x in _prefixes(prop['pattern'])):
            return False
    return True


def _json_equal(a, b):
    """JSON Schema equality for the subset's scalars: true is not 1, 1 equals 1.0."""
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None:
        return type(a) is type(b) and a == b
    if isinstance(a, str) or isinstance(b, str):
        return type(a) is type(b) and a == b
    if isinstance(a, (dict, list)) or isinstance(b, (dict, list)):
        return False
    return Decimal(str(a)) == Decimal(str(b))


def status_listed(status, statuses):
    return any(status == s if isinstance(s, int) else s['from'] <= status <= s['to'] for s in statuses)


def parse_cidr(cidr):
    """An ipaddress network for a CIDR with host bits zero, else ValueError."""
    import ipaddress
    try:
        return ipaddress.ip_network(cidr, strict=True)
    except ValueError as error:
        raise ValueError(f'cidr {cidr!r}: {error}') from None


def check_egress_range(where, egress):
    parse_cidr(egress['cidr'])
    for port in egress['ports']:
        if isinstance(port, dict) and port['from'] > port['to']:
            raise ValueError(f'{where}: port range {port["from"]}-{port["to"]} is empty')


def _port_in(port, ports):
    return any(port == p if isinstance(p, int) else p['from'] <= port <= p['to'] for p in ports)


def egress_allows(grant, protocol, host, port):
    """Whether a granted network lease allows a connection: a host destination by
    exact name or address and port, a range destination when host is an IP address
    in the network and the port is listed. For a DNS name the range is checked
    against each address the name resolves to at connect time, not here."""
    import ipaddress
    try:
        address = ipaddress.ip_address(host.strip('[]'))
    except ValueError:
        address = None
    for d in grant.get('egress', []):
        if d['protocol'] != protocol:
            continue
        if 'host' in d and d['host'] == host and d['port'] == port:
            return True
        if 'cidr' in d and address is not None and address in parse_cidr(d['cidr']) and _port_in(port, d['ports']):
            return True
    return False


def network_enforcement(provider):
    """What the core reports in a network grant's enforcement (ABI 1.2): 'enforced'
    when a provider blocks other destinations (ozmad), 'cooperative' on a
    conventional host, where only the capability's own check applies."""
    return 'enforced' if provider == 'ozmad' else 'cooperative'


def resolve_egress(manifest, lease, policy):
    """The destinations a network lease is granted: its own, or its profile's from
    local policy egress_profiles. A profile with a range needs an ABI 1.2 manifest,
    since only a 1.2 connection can carry a range grant."""
    egress = lease['egress']
    if 'profile' not in egress:
        return [egress]
    profiles = policy.get('egress_profiles', {})
    if egress['profile'] not in profiles:
        raise ValueError(f'{manifest["id"]}: lease {lease["id"]} egress profile {egress["profile"]} '
                         'is not defined by local policy')
    destinations = profiles[egress['profile']]
    for d in destinations:
        if 'cidr' in d:
            check_egress_range(f'egress profile {egress["profile"]}', d)
            if manifest['contract']['minor'] < 2:
                raise ValueError(f'{manifest["id"]}: lease {lease["id"]} egress profile {egress["profile"]} '
                                 'resolves to a range, which needs contract ABI 1.2')
    return destinations


# ABI 1.1 additions to the manifest (revision 4).
HOST_LEASE_KINDS = frozenset({'host-network', 'host-service'})


def host_matches(pattern, host):
    """Whether a Host value (case-insensitive, port removed) matches an exact name or a
    '*.' pattern, which needs one or more labels before its suffix."""
    host = host.lower()
    if host.startswith('['):
        host = host[:host.index(']') + 1]
    else:
        host = host.rsplit(':', 1)[0] if host.count(':') == 1 else host
    if pattern.startswith('*.'):
        return host.endswith(pattern[1:]) and len(host) > len(pattern) - 1
    return host == pattern


def host_within(claim, pattern):
    """Whether every host a claim matches is matched by a policy pattern."""
    if claim == pattern:
        return True
    if pattern.startswith('*.'):
        return claim.removeprefix('*.').endswith(pattern[1:])
    return False


def resolve_host(claims, host):
    """(capability, claim) whose Host claim the edge hands host to, or None: an exact
    name beats a wildcard, and a longer wildcard suffix beats a shorter one."""
    found = [(owner, c) for owner, c in claims if host_matches(c['host'], host)]
    if not found:
        return None
    return max(found, key=lambda row: (not row[1]['host'].startswith('*.'), len(row[1]['host'])))


def abi_manifest_features(manifest):
    """The ABI 1.1 fields a manifest uses. A 1.0 manifest may use none."""
    used = []
    for route in manifest['routes']:
        for field in ('principals', 'client_cert', 'max_message_bytes'):
            if field in route:
                used.append(f'route {route["id"]} {field}')
        if route['path'].endswith('/'):
            used.append(f'route {route["id"]} trailing-slash template')
    for i, a in enumerate(manifest['routes']):
        for b in manifest['routes'][i + 1:]:
            if shape(a['path']) == shape(b['path']) and methods_of(a) & methods_of(b) and a['kind'] != b['kind']:
                used.append(f'routes {a["id"]} and {b["id"]} share a template as http and websocket')
    for lease in manifest['resources']:
        if lease['kind'] in HOST_LEASE_KINDS:
            used.append(f'{lease["kind"]} lease {lease["id"]}')
        if 'overlap' in lease:
            used.append(f'lease {lease["id"]} overlap')
    if manifest.get('host_routes'):
        used.append('host_routes')
    for field in ('ping_interval_ms', 'ping_timeout_ms'):
        if field in manifest.get('lifecycle', {}):
            used.append(f'lifecycle {field}')
    return used


def verify_manifest(doc):
    _manifest_validator.validate(doc)
    m = doc['manifest']
    check_signatures(doc)
    for what, rows, key in (('route', m['routes'], 'id'), ('resource', m['resources'], 'id')):
        ids = [r[key] for r in rows]
        if len(ids) != len(set(ids)):
            raise ValueError(f'{m["id"]}: duplicate {what} id')
    for what, rows in (('provided contract', [(p['contract'], p['major']) for p in m['provides']]),
                       ('required contract', [(r['contract'], r['major']) for r in m['requires']]),
                       ('published topic', [(t['topic'], t['major']) for t in m['events']['publish']]),
                       ('subscribed topic', [(t['topic'], t['major']) for t in m['events']['subscribe']])):
        if len(rows) != len(set(rows)):
            raise ValueError(f'{m["id"]}: duplicate {what}')
    provided = {(p['contract'], p['major']) for p in m['provides']}
    for r in m['requires']:
        if (r['contract'], r['major']) in provided:
            raise ValueError(f'{m["id"]}: requires a contract it provides')
    for i, route in enumerate(m['routes']):
        if route.get('auth', 'required') == 'required' and route.get('scope') not in SCOPE_RANK:
            raise ValueError(f'{m["id"]}: route {route["id"]} has no scope')
        if route['kind'] == 'websocket' and route['methods'] != ['GET']:
            raise ValueError(f'{m["id"]}: websocket route {route["id"]} must be GET only')
        names = [value for kind, value in template(route['path']) if kind != 'static']
        if len(names) != len(set(names)):
            raise ValueError(f'{m["id"]}: route {route["id"]} repeats a parameter name')
        for other in m['routes'][i + 1:]:
            if route_conflict(route, other):
                raise ValueError(f'{m["id"]}: routes {route["id"]} and {other["id"]} conflict')
        if route.get('auth') == 'none' and 'principals' in route:
            raise ValueError(f'{m["id"]}: route {route["id"]} is auth none and has no principals')
        if 'max_message_bytes' in route and route['kind'] != 'websocket':
            raise ValueError(f'{m["id"]}: route {route["id"]} max_message_bytes is for websocket routes')
    if m['contract']['minor'] < 1 and (used := abi_manifest_features(m)):
        raise ValueError(f'{m["id"]}: uses ABI 1.1 ({"; ".join(used)}) but declares contract '
                         f'{m["contract"]["major"]}.{m["contract"]["minor"]}')
    if m['contract']['minor'] < 2 and (used := abi12_manifest_features(m)):
        raise ValueError(f'{m["id"]}: uses ABI 1.2 ({"; ".join(used)}) but declares contract '
                         f'{m["contract"]["major"]}.{m["contract"]["minor"]}')
    if m['contract']['minor'] < 3 and (used := abi13_manifest_features(m)):
        raise ValueError(f'{m["id"]}: uses ABI 1.3 ({"; ".join(used)}) but declares contract '
                         f'{m["contract"]["major"]}.{m["contract"]["minor"]}')
    if m['contract']['minor'] < 4 and (used := abi14_manifest_features(m)):
        raise ValueError(f'{m["id"]}: uses ABI 1.4 ({"; ".join(used)}) but declares contract '
                         f'{m["contract"]["major"]}.{m["contract"]["minor"]}')
    if m['contract']['minor'] < 5 and (used := abi15_manifest_features(m)):
        raise ValueError(f'{m["id"]}: uses ABI 1.5 ({"; ".join(used)}) but declares contract '
                         f'{m["contract"]["major"]}.{m["contract"]["minor"]}')
    for route in m['routes']:
        if 'browser_session' in route:
            check_optional_session(m['id'], route)
        if 'credential' in route:
            check_credential_route(m['id'], route)
        if 'forward' in route:
            check_forward_policy(m['id'], route)
    for lease in m['resources']:
        if 'cidr' in lease.get('egress', {}):
            check_egress_range(f'{m["id"]}: lease {lease["id"]}', lease['egress'])
    if 'objects' in m:
        check_objects(m['id'], m['objects'])
    lifecycle = m.get('lifecycle', {})
    if lifecycle.get('ping_timeout_ms', PING_TIMEOUT_MS) >= lifecycle.get('ping_interval_ms', PING_INTERVAL_MS):
        raise ValueError(f'{m["id"]}: ping_timeout_ms must be less than ping_interval_ms')
    ports = {r['id'] for r in m['resources'] if r['kind'] == 'port'}
    claims = m.get('host_routes', [])
    if len({c['id'] for c in claims}) != len(claims) or len({c['host'] for c in claims}) != len(claims):
        raise ValueError(f'{m["id"]}: duplicate host route id or host')
    for claim in claims:
        if claim['listener'] not in ports:
            raise ValueError(f'{m["id"]}: host route {claim["id"]} listener {claim["listener"]} is not a port lease')
    return m


def _cycle(graph):
    state, path = {}, []

    def visit(node):
        state[node] = 'open'
        path.append(node)
        for dep in sorted(graph[node]):
            if state.get(dep) == 'open':
                return path[path.index(dep):] + [dep]
            if dep not in state and (found := visit(dep)):
                return found
        path.pop()
        state[node] = 'done'
        return None

    for node in sorted(graph):
        if node not in state and (found := visit(node)):
            return found
    return None


def verify_set(docs, core, route_policy=DEFAULT_ROUTE_POLICY):
    """Check a set of manifests against one core and the local route policy.
    Returns a dependency-first load order."""
    manifests = [verify_manifest(d) for d in docs]
    if 'reserved_prefixes' in core:
        raise ValueError('core reserved_prefixes is replaced by reserved_routes (path templates)')
    by_id = {}
    for m in manifests:
        if m['id'] in by_id:
            raise ValueError(f'duplicate capability {m["id"]}')
        by_id[m['id']] = m
    abi = core['contract']
    for m in manifests:
        if m['contract']['major'] != abi['major'] or m['contract']['minor'] > abi['minor']:
            raise ValueError(f'{m["id"]}: contract ABI {m["contract"]} is not served by core {abi}')
    providers = {(c['contract'], c['major']): ('core', c['minor']) for c in core['contracts']}
    for m in manifests:
        for p in m['provides']:
            key = (p['contract'], p['major'])
            if key in providers:
                raise ValueError(f'{p["contract"]}/{p["major"]} is provided by both '
                                 f'{providers[key][0]} and {m["id"]}')
            providers[key] = (m['id'], p['minor'])
    # Revision 8: one provider per object type in a set, as for contracts.
    object_types = {}
    for m in manifests:
        for obj in m.get('objects', []):
            if obj['type'] in object_types:
                raise ValueError(f'object type {obj["type"]} is declared by both {object_types[obj["type"]]} '
                                 f'and {m["id"]}')
            object_types[obj['type']] = m['id']
    graph = {m['id']: set() for m in manifests}
    for m in manifests:
        for r in m['requires']:
            owner, minor = providers.get((r['contract'], r['major']), (None, None))
            if owner is None:
                raise ValueError(f'{m["id"]}: requires {r["contract"]}/{r["major"]} with no provider')
            if minor < r['min_minor']:
                raise ValueError(f'{m["id"]}: requires {r["contract"]}/{r["major"]}.{r["min_minor"]} '
                                 f'but {owner} provides minor {minor}')
            if owner != 'core':
                graph[m['id']].add(owner)
    if cycle := _cycle(graph):
        raise ValueError('dependency cycle: ' + ' -> '.join(cycle))
    reserved = core['reserved_routes']
    for i, a in enumerate(reserved):
        for b in reserved[i + 1:]:
            if route_conflict(a, b):
                raise ValueError(f'core routes {a["path"]} and {b["path"]} conflict')
    owned = []
    for m in manifests:
        check_route_policy(m, route_policy)
        for route in m['routes']:
            for c in reserved:
                if core_conflict(c, route):
                    raise ValueError(f'{m["id"]}: route {route["id"]} {route["path"]} conflicts with '
                                     f'reserved core route {c["path"]}')
            for owner, other in owned:
                if route_conflict(other, route):
                    raise ValueError(f'{m["id"]}: route {route["id"]} {route["path"]} conflicts with '
                                     f'route {other["id"]} of {owner}')
        owned += [(m['id'], r) for r in m['routes']]
    claimed = {}
    for m in manifests:
        for claim in m.get('host_routes', []):
            for host in core.get('hosts', []):
                if host_matches(claim['host'], host):
                    raise ValueError(f'{m["id"]}: host route {claim["id"]} claims controller host {host}')
            if claim['host'] in claimed:
                raise ValueError(f'{m["id"]}: host route {claim["id"]} {claim["host"]} is also claimed by '
                                 f'{claimed[claim["host"]]}')
            claimed[claim['host']] = m['id']
    publishers = {(t['topic'], t['major']): 'core' for t in core['topics']}
    for m in manifests:
        for t in m['events']['publish']:
            key = (t['topic'], t['major'])
            if key in publishers:
                raise ValueError(f'topic {t["topic"]}/{t["major"]} is published by both {publishers[key]} and {m["id"]}')
            publishers[key] = m['id']
    for m in manifests:
        for t in m['events']['subscribe']:
            # A wildcard subscription is a pattern; it need not match a loaded topic.
            if not t['topic'].endswith('.*') and (t['topic'], t['major']) not in publishers:
                raise ValueError(f'{m["id"]}: subscribes to {t["topic"]}/{t["major"]} with no publisher')
    order, done = [], set()

    def place(node):
        if node not in done:
            done.add(node)
            for dep in sorted(graph[node]):
                place(dep)
            order.append(node)
    for node in sorted(graph):
        place(node)
    return order


def check_update(docs, new, core, route_policy=DEFAULT_ROUTE_POLICY):
    """Admit a staged update only if the set with it replacing its predecessor verifies."""
    ids = [d['manifest']['id'] for d in docs]
    if new['manifest']['id'] not in ids:
        raise ValueError(f'{new["manifest"]["id"]} is not loaded')
    return verify_set([new if d['manifest']['id'] == new['manifest']['id'] else d for d in docs], core,
                      route_policy)


def check_dispatch(doc, dispatch_doc):
    """The manifest's dispatch names a template whose resources are its lease requests."""
    sys.path.insert(0, str(ROOT / 'tools'))
    from service_dispatch import verify as verify_dispatch
    verify_dispatch(dispatch_doc)
    m = doc['manifest']
    ref = m['dispatch']['template']
    template = next((t for t in dispatch_doc['templates']
                     if (t['id'], t['revision']) == (ref['id'], ref['revision'])), None)
    if template is None:
        raise ValueError(f'{m["id"]}: dispatch template {ref["id"]}@{ref["revision"]} not found')
    if template['instanceKey'] != m['dispatch']['instance_key']:
        raise ValueError(f'{m["id"]}: dispatch instance_key differs from its template')
    want = {r['id']: (r['use'], r.get('share_within'), r['access']) for r in m['resources']}
    have = {r['id']: (r['use'], r.get('shareWithin'), r['access']) for r in template['resources']}
    if want != have:
        raise ValueError(f'{m["id"]}: template resources differ from manifest lease requests')


def resolve_route(docs, method, path, core=None, upgrade=False):
    """(owner, route) the edge dispatches to, or None for no route.

    Among the templates that match the raw path and list the method, the one
    with the highest precedence wins: comparing segment by segment, a static
    segment beats a parameter, which beats a tail. A path that some template
    matches but none for this method resolves to ('method', None). With core,
    the core's reserved routes take part and resolve to ('core', route).
    An http and a websocket route may share the winning template (ABI 1.1):
    an upgrade request (upgrade=True) takes the websocket route and any other
    request the http route; with only one of them, it is taken either way.
    """
    candidates = [('core', r) for r in (core or {}).get('reserved_routes', [])]
    candidates += [(d['manifest']['id'], r) for d in docs for r in d['manifest']['routes']]
    matched = [(owner, r) for owner, r in candidates if match(r['path'], path) is not None]
    listed = [(owner, r) for owner, r in matched if method in methods_of(r)]
    if not listed:
        return ('method', None) if matched else None
    best = max(precedence(r['path']) for _, r in listed)
    top = [row for row in listed if precedence(row[1]['path']) == best]
    want = 'websocket' if upgrade else 'http'
    return next((row for row in top if row[1].get('kind', want) == want), top[0])


def check_context(route, context, minor=None):
    """The core's context against the route's auth. An auth none route gets no
    principal; any other route needs a principal of a kind the route accepts
    (principals, default user) granted the route's scope or a higher one.
    context.client_cert appears only on a client_cert route, auth none included.

    Revision 7: an auth none route with browser_session optional admits exactly a
    browser-session user principal (auth_method browser_session, with session and
    scopes; no scope check, the route has none), or none; context.auth_failed
    (true) only there and only without a principal."""
    if 'client_cert' in context and 'client_cert' not in route:
        raise Fault('invalid_request', f'route {route["id"]} does not take a client certificate')
    if 'credentials' in context:
        declared = route.get('credential')
        got = context['credentials']
        if declared is None or minor is not None and minor < 6:
            raise Fault('invalid_request', f'route {route["id"]} does not take credential lists')
        sources = [(source['in'], source['name']) for source in declared['sources']]
        positions = []
        for item in got:
            source = (item['in'], item['name'])
            if item['kind'] != declared['kind'] or source not in sources:
                raise Fault('invalid_request', f'route {route["id"]} credential list has an undeclared source')
            positions.append(sources.index(source))
        if not positions or positions != sorted(set(positions)):
            raise Fault('invalid_request', f'route {route["id"]} credential list is not uniquely ordered')
        if context.get('credential') != got[0]:
            raise Fault('invalid_request', f'route {route["id"]} credential is not the first list entry')
    elif ('credential' in context and minor is not None and minor >= 6
          and len(route.get('credential', {}).get('sources', [])) > 1):
        raise Fault('invalid_request', f'route {route["id"]} ABI 1.6 multi-source credential needs a credentials list')
    if 'credential' in context:
        declared = route.get('credential')
        got = context['credential']
        if declared is None:
            raise Fault('invalid_request', f'route {route["id"]} takes no credential')
        if got['kind'] != declared['kind'] or not any(
                (src['in'], src['name']) == (got['in'], got['name']) for src in declared['sources']):
            raise Fault('invalid_request', f'route {route["id"]} credential does not match its declaration')
    if 'auth_failed' in context:
        if not optional_session(route):
            raise Fault('invalid_request', f'route {route["id"]} takes no optional browser session')
        if context['auth_failed'] is not True or 'principal' in context:
            raise Fault('invalid_request', 'auth_failed is true and only without a principal')
    if route.get('auth') == 'none' and optional_session(route) and 'principal' in context:
        principal = context['principal']
        if (principal.get('kind') != 'user' or context.get('auth_method') != 'browser_session'
                or 'session' not in context or not context.get('scopes')):
            raise Fault('invalid_request', f'route {route["id"]} admits only a browser-session user principal')
        if set(context['scopes']) - set(SCOPE_RANK):
            raise Fault('invalid_request', 'scopes are read, write and admin')
        if route.get('client_cert') == 'required' and 'client_cert' not in context:
            raise Fault('denied', f'route {route["id"]} needs a client certificate')
        return
    if route.get('auth') == 'none':
        if 'principal' in context or 'scopes' in context:
            raise Fault('invalid_request', f'route {route["id"]} is unauthenticated but the context has a principal')
        if route.get('client_cert') == 'required' and 'client_cert' not in context:
            raise Fault('denied', f'route {route["id"]} needs a client certificate')
        return
    if 'principal' not in context:
        raise Fault('denied', f'route {route["id"]} needs an authenticated principal')
    kind = context['principal']['kind']
    if context.get('auth_method') == 'node_credential' and kind != 'node':
        raise Fault('invalid_request', 'node_credential authenticates only a node principal')
    if kind not in route.get('principals', ['user']):
        raise Fault('denied', f'route {route["id"]} does not accept a {kind} principal')
    if route.get('client_cert') == 'required' and 'client_cert' not in context:
        raise Fault('denied', f'route {route["id"]} needs a client certificate')
    if not satisfies(context['scopes'], route['scope']):
        raise Fault('denied', f'route {route["id"]} needs scope {route["scope"]}')


def _payload_route(docs, payload, core=None):
    """The route the core resolved for an http payload: an upgrade or not, whichever has the payload's ID."""
    found = resolve_route(docs, payload['method'], payload['path'], core)
    if found is not None and found[1] is not None and found[1].get('id') != payload['route']:
        other = resolve_route(docs, payload['method'], payload['path'], core, upgrade=True)
        if other is not None and other[1] is not None and other[1].get('id') == payload['route']:
            return other
    return found


def authorize_http(docs, payload, core=None):
    """Recheck, as the core does before dispatch, the route and the context's authority."""
    found = _payload_route(docs, payload, core)
    if found is None or found[1] is None or found[1].get('id') != payload['route']:
        raise Fault('not_found', f'no route {payload["route"]} for {payload["method"]} {payload["path"]}')
    check_context(found[1], payload['context'])
    return found


# Frames.

def _wire_text(value):
    """JSON text of a wire value, member order kept and numbers exact. A sender never
    writes a number token over MAX_NUMBER_CHARS: it refuses the value (invalid_request)."""
    if isinstance(value, dict):
        return '{' + ','.join(json.dumps(k, ensure_ascii=False) + ':' + _wire_text(v) for k, v in value.items()) + '}'
    if isinstance(value, (list, tuple)):
        return '[' + ','.join(_wire_text(v) for v in value) + ']'
    if value is None or isinstance(value, (bool, str)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, int):
        text = str(value) if abs(value) < 10 ** MAX_NUMBER_CHARS else 'x' * (MAX_NUMBER_CHARS + 1)
    elif isinstance(value, Decimal):
        if not value.is_finite():
            raise Fault('invalid_request', 'NaN and Infinity are not JSON')
        text = str(value)
    elif isinstance(value, float):
        if value != value or value in (float('inf'), float('-inf')):
            raise Fault('invalid_request', 'NaN and Infinity are not JSON')
        text = repr(value)
    else:
        raise Fault('invalid_request', f'not a JSON value: {type(value).__name__}')
    if len(text) > MAX_NUMBER_CHARS:
        raise Fault('invalid_request', f'number token over {MAX_NUMBER_CHARS} characters')
    return text


def encode_frame(envelope):
    body = _wire_text(envelope).encode('utf-8')
    if not 0 < len(body) <= MAX_FRAME_BYTES:
        raise Fault('resource_exhausted', f'frame of {len(body)} bytes exceeds {MAX_FRAME_BYTES}')
    return struct.pack('>I', len(body)) + body


def _no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise Close(f'duplicate JSON object key {key!r}')
        out[key] = value
    return out


def _no_constant(name):
    raise Close(f'non-JSON constant {name}')


def _number_token(text):
    if len(text) > MAX_NUMBER_CHARS:
        raise Close(f'number token of {len(text)} characters exceeds {MAX_NUMBER_CHARS}')
    return text


def _int_token(text):
    return int(_number_token(text))


def _decimal_token(text):
    # Exact: the receipt digest needs the value the sender wrote, not its double.
    return Decimal(_number_token(text))


def strict_loads(body):
    """Strict wire JSON: duplicate keys, NaN, Infinity, invalid UTF-8 and number
    tokens over MAX_NUMBER_CHARS raise Close. Integers are exact ints; other
    numbers exact Decimals."""
    try:
        text = body.decode('utf-8')
        return json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constant,
                          parse_int=_int_token, parse_float=_decimal_token)
    except Close:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise Close(f'not UTF-8 JSON: {error}') from None


def read_frame(data):
    """Split one length-prefixed frame from data. Returns (envelope, rest)."""
    if len(data) < 4:
        raise Close('short length prefix')
    (length,) = struct.unpack('>I', data[:4])
    if length == 0 or length > MAX_FRAME_BYTES:
        raise Close(f'frame length {length} outside 1..{MAX_FRAME_BYTES}')
    if len(data) - 4 < length:
        raise Close('truncated frame')
    return strict_loads(data[4:4 + length]), data[4 + length:]


def valid_request_id(value):
    return isinstance(value, str) and 0 < len(value) <= 128 and set(value.encode()) <= REQUEST_ID_CHARS


def _result_shape(result, minor):
    """A result is exactly {"Ok": v} or {"Err": f}; from ABI 1.3 also {"Err": f, "code": c}."""
    if not isinstance(result, dict):
        return False
    if len(result) == 1 and set(result) <= {'Ok', 'Err'}:
        return True
    return minor >= 3 and set(result) == {'Err', 'code'}


def envelope_kind(env, minor=None):
    """Return 'request' or 'response', or raise Close for a frame that is not an envelope.

    minor is the connection's negotiated contract minor (default: this ABI). Below
    1.3 a result with a code is not an envelope, like any other extra member."""
    if minor is None:
        minor = ABI['minor']
    if not isinstance(env, dict) or set(env) not in (REQUEST_KEYS, RESPONSE_KEYS):
        raise Close('not a broker envelope')
    version, request_id = env['protocol_version'], env['request_id']
    if isinstance(version, bool) or not isinstance(version, int) or not isinstance(request_id, str):
        raise Close('envelope field types')
    kind = 'request' if 'operation' in env else 'response'
    if kind == 'request' and (env['operation'] not in OPERATIONS or not isinstance(env['payload'], dict)):
        raise Close('unknown operation')
    if kind == 'response' and not _result_shape(env['result'], minor):
        raise Close('result is not Ok or Err')
    return kind


def check_envelope(env, minor=None):
    """Return 'request' or 'response'. Raise Close, Discard or Fault('invalid_request').

    A request with an invalid request_id is discarded: a reply would have to
    echo the ID, and a response with an invalid ID is not a valid frame.
    """
    kind = envelope_kind(env, minor)
    version, request_id = env['protocol_version'], env['request_id']
    if not valid_request_id(request_id):
        raise Discard('request_id must be 1..128 of [A-Za-z0-9._-]')
    if version != PROTOCOL_VERSION:
        raise Fault('invalid_request', f'protocol_version {version}')
    try:
        _frame_validator.validate(env)
    except ValidationError as error:
        raise Fault('invalid_request', error.message) from None
    return kind


def check_request(env, sender):
    """Direction and authority rules for a request frame from sender ('core' or 'capability')."""
    op = env['operation']
    if sender not in SENDERS[op]:
        raise Fault('invalid_request', f'{sender} may not send {op}')
    has_context = 'context' in env['payload']
    if sender == 'capability' and has_context:
        raise Fault('denied', 'authority comes from the core, not from capability payloads')
    if sender == 'core' and op in ('rpc', 'event') and not has_context:
        raise Fault('invalid_request', f'core {op} must carry its context')


def negotiate(core_abi, offered):
    if offered['major'] != core_abi['major']:
        raise Fault('unsupported', f'contract major {offered["major"]} is not {core_abi["major"]}')
    if offered['minor'] > core_abi['minor']:
        raise Fault('unsupported', f'contract minor {offered["minor"]} is newer than {core_abi["minor"]}')
    return {'major': offered['major'], 'minor': offered['minor']}


def abi_features(env):
    """The ABI 1.1 fields a request frame uses. A connection that negotiated 1.0
    never carries one: the sender leaves them out and the receiver answers one
    with invalid_request (check_abi)."""
    op, p = env['operation'], env['payload']
    used = []
    if op == 'hello' and 'readmit' in p:
        used.append('hello readmit')
    if op in ('http', 'rpc'):
        used += [f'{op} context {k}' for k in ('auth_method', 'client_cert') if k in p.get('context', {})]
    if op == 'rpc':
        used += [f'rpc {k}' for k in ('streamed', 'response_stream') if k in p]
    if op == 'stream' and 'continues' in p:
        used.append('stream continues')
    if op == 'lifecycle' and p.get('phase') == 'ping':
        used.append('lifecycle ping')
    if op == 'lifecycle' and 'leases' in p:
        used.append('lifecycle leases')
    return used


def abi12_features(env):
    """The ABI 1.2 fields a request frame uses (revision 5): an http context
    credential, and in register leases an egress range or an enforcement report."""
    op, p = env['operation'], env['payload']
    used = []
    if op == 'http' and 'credential' in p.get('context', {}):
        used.append('http context credential')
    if op == 'lifecycle':
        for grant in p.get('leases', []):
            if 'enforcement' in grant:
                used.append(f'lease {grant["id"]} enforcement')
            if any('cidr' in d for d in grant.get('egress', [])):
                used.append(f'lease {grant["id"]} egress range')
    return used


def abi14_features(env):
    """The ABI 1.4 fields a request frame uses (revision 7): http context auth_failed."""
    if env['operation'] == 'http' and 'auth_failed' in env['payload'].get('context', {}):
        return ['http context auth_failed']
    return []


def abi16_features(env):
    """The ABI 1.6 wire field: all present HTTP credential sources."""
    if env['operation'] == 'http' and 'credentials' in env['payload'].get('context', {}):
        return ['http context credentials']
    return []


def check_abi(env, minor):
    """invalid_request for a field of a minor above the connection's: 1.1 at
    minor 0, 1.2 below minor 2, 1.4 below minor 4. (The 1.3 field, a fault code,
    is in responses; envelope_kind closes on it below 1.3.)"""
    if minor < 1 and (used := abi_features(env)):
        raise Fault('invalid_request', f'{", ".join(used)} needs contract ABI 1.1')
    if minor < 2 and (used := abi12_features(env)):
        raise Fault('invalid_request', f'{", ".join(used)} needs contract ABI 1.2')
    if minor < 4 and (used := abi14_features(env)):
        raise Fault('invalid_request', f'{", ".join(used)} needs contract ABI 1.4')
    if minor < 6 and (used := abi16_features(env)):
        raise Fault('invalid_request', f'{", ".join(used)} needs contract ABI 1.6')


def check_hello_result(result, minor):
    """The capability's check of an Ok hello result at the negotiated minor. From
    ABI 1.2 every result carries core_receipts; below it core_receipts comes only
    with readmitted. A violation is an invalid response (backend_unavailable)."""
    _results['helloResult'].validate(result)
    if minor >= 2 and 'core_receipts' not in result:
        raise Fault('backend_unavailable', 'an ABI 1.2 hello result carries core_receipts')
    if minor < 2 and 'core_receipts' in result and not result.get('readmitted'):
        raise Fault('backend_unavailable', 'core_receipts without readmitted needs ABI 1.2')
    return result


def reconnect_core_receipts(result):
    """What a reconnected worker assumes about the core's receipts: the result's
    core_receipts, or 'lost' when it carries none (a 1.1 plain hello)."""
    return result.get('core_receipts', 'lost')


def check_result(operation, result, phase=None, method=None):
    """Validate an Ok value against the request it answers.

    phase is the lifecycle phase, or for http the route kind ('http' or 'websocket').
    """
    if 'Err' in result:
        # The schema's pattern is not enough in Python, whose $ also matches before
        # a final newline; the code is the whole string.
        if 'code' in result and not (isinstance(result['code'], str) and FAULT_CODE.fullmatch(result['code'])):
            raise Fault('backend_unavailable', 'a fault code is [a-z0-9_.]{1,64}')
        return
    name = {'hello': 'helloResult', 'http': 'httpResult', 'stream': 'ack', 'event': 'ack'}.get(operation)
    if operation == 'lifecycle':
        name = 'healthResult' if phase == 'health' else 'ack'
    if name:
        _results[name].validate(result['Ok'])
    if operation == 'http' and result['Ok']['status'] == 101 and phase != 'websocket':
        raise Fault('backend_unavailable', 'status 101 answers only a websocket route')
    if operation == 'http':
        try:
            check_body_headers(result['Ok'], method)
        except Fault as fault:
            raise Fault('backend_unavailable', f'invalid response: {fault}') from None
    if operation == 'rpc' and isinstance(result['Ok'], dict) and 'streamed' in result['Ok']:
        if phase != 'stream' or result['Ok']['streamed'] is not True:
            raise Fault('backend_unavailable', 'a streamed rpc response needs a request with response_stream')


CONTENT_LENGTH_DIGITS = 16  # at most 2^53 - 1 fits


def check_body_headers(message, method=None):
    """content-length against the body of a forwarded request or an http result.

    invalid_request for: transfer-encoding (body framing is the wire's, the core
    never forwards it); content-length repeated (two fields or a list, even with
    equal values) or not 1 to 16 decimal digits; an inline body whose decoded
    length differs from it; neither inline nor streamed body with a non-zero
    length. A streamed body completes only with exactly the declared length
    (request_body_end).
    """
    if method == 'HEAD' and (message.get('streamed') or message.get('body_b64')):
        # Revision 5: a HEAD result has no body; its content-length, if any, is the
        # length a GET would return and is not compared with a body.
        raise Fault('invalid_request', 'a HEAD result has no body')
    names = [name for name, _ in message.get('headers', [])]
    if 'transfer-encoding' in names:
        raise Fault('invalid_request', 'transfer-encoding is not forwarded')
    values = [value for name, value in message.get('headers', []) if name == 'content-length']
    if not values:
        return None
    if len(values) > 1:
        raise Fault('invalid_request', 'repeated content-length')
    value = values[0]
    if not (0 < len(value) <= CONTENT_LENGTH_DIGITS and value.isascii() and value.isdigit()):
        raise Fault('invalid_request', f'malformed content-length {value!r}')
    declared = int(value)
    if method == 'HEAD':
        return declared
    if 'body_b64' in message:
        actual = len(base64.b64decode(message['body_b64']))
        if actual != declared:
            raise Fault('invalid_request', f'content-length {declared} but the inline body has {actual} bytes')
    elif not message.get('streamed') and declared != 0:
        raise Fault('invalid_request', f'content-length {declared} without a body')
    return declared


def edge_request_body(headers, route):
    """What the edge answers before dispatch for a request's body framing, or None to forward.

    headers is the client's list of (name, value). 400 for content-length repeated
    or malformed (as check_body_headers) or sent together with transfer-encoding;
    413 for a declared length over the route's max_body_bytes.
    """
    lower = [(n.lower(), v) for n, v in headers]
    values = [v for n, v in lower if n == 'content-length']
    if values and any(n == 'transfer-encoding' for n, _ in lower):
        return 400
    if len(values) > 1:
        return 400
    if values:
        value = values[0].strip()
        if not (0 < len(value) <= CONTENT_LENGTH_DIGITS and value.isascii() and value.isdigit()):
            return 400
        limit = route.get('max_body_bytes')
        if limit is not None and int(value) > limit:
            return 413
    return None


def check_inbound(manifest, env, minor=None):
    """What the capability end checks on a core request before it runs it.

    With minor, the negotiated contract minor, a 1.1 field on a 1.0 connection
    is invalid_request first (check_abi).

    http: the route must be the capability's, list the method, match the path
    and be the highest-precedence route of this capability for that method and
    path; the context must fit the route's auth and scope. rpc: the
    contract must be provided. event: the topic must match a subscription,
    exactly or through a trailing wildcard.
    """
    if minor is not None:
        check_abi(env, minor)
    p = env['payload']
    if env['operation'] == 'http':
        # Route IDs are unique within one capability only.
        route = next((r for r in manifest['routes'] if r['id'] == p['route']), None)
        if route is None:
            raise Fault('not_found', f'no route {p["route"]}')
        if p['method'] not in route['methods']:
            raise Fault('invalid_request', f'route {route["id"]} does not list {p["method"]}')
        if match(route['path'], p['path']) is None:
            raise Fault('not_found', f'{p["path"]} does not match route {route["id"]}')
        # Precedence among the capability's own routes: a higher-precedence route
        # of this capability that also lists the method and matches the path wins.
        best = resolve_route([{'manifest': manifest}], p['method'], p['path'], upgrade=route['kind'] == 'websocket')
        if best is None or best[1] is None or best[1]['id'] != route['id']:
            raise Fault('not_found', f'{p["path"]} resolves to route {best[1]["id"]}, not {route["id"]}')
        check_body_headers(p)
        check_context(route, p['context'], minor=minor)
    elif env['operation'] == 'rpc':
        if not any((c['contract'], c['major']) == (p['contract'], p['major']) for c in manifest['provides']):
            raise Fault('unsupported', f'{p["contract"]}/{p["major"]} is not provided')
    elif env['operation'] == 'event':
        if not subscribed(manifest, p['topic'], p['major']):
            raise Fault('not_found', f'not subscribed to {p["topic"]}/{p["major"]}')


def handler_error(operation):
    """Result when a capability handler fails with an unexpected error."""
    if operation == 'http':
        return {'Ok': {'status': 500, 'headers': []}}
    return {'Err': 'unavailable' if operation == 'lifecycle' else 'backend_unavailable'}


def body_limit(received_bytes, route):
    """Result once a streamed request body passes the route's max_body_bytes, else None.

    It is an HTTP response in an Ok result, not a fault.
    """
    limit = route.get('max_body_bytes')
    if limit is None or received_bytes <= limit:
        return None
    return {'Ok': {'status': 413, 'headers': [['content-type', 'application/json']],
                   'body_b64': 'eyJkZXRhaWwiOiJyZXF1ZXN0IGJvZHkgdG9vIGxhcmdlIn0='}}


def websocket_message(size, max_message_bytes=WEBSOCKET_MESSAGE_BYTES, minor=0):
    """How a side forwards a WebSocket message of size bytes on a route.

    'send': one chunk. {'fragments': n} (ABI 1.1): n chunks of the same kind, all
    but the last with continues, each at most 32 KiB. A message over the route's
    max_message_bytes (32 KiB on a 1.0 connection) closes the socket with 1009.
    """
    limit = max_message_bytes if minor >= 1 else WEBSOCKET_MESSAGE_BYTES
    if size > limit:
        return {'chunk': 'close', 'close_code': 1009}
    if size <= WEBSOCKET_MESSAGE_BYTES:
        return 'send'
    return {'fragments': -(-size // WEBSOCKET_MESSAGE_BYTES)}


class MessageAssembler:
    """Receiver of WebSocket messages on one stream direction (ABI 1.1 fragments).

    feed returns 'fragment' while a message continues, 'message' when it ends,
    or a close with 1009 once a message passes max_message_bytes. A chunk of the
    other kind before the message ends is invalid_request; a close discards a
    partial message.
    """

    def __init__(self, max_message_bytes=WEBSOCKET_MESSAGE_BYTES):
        self.limit, self.kind, self.size = max_message_bytes, None, 0

    def feed(self, chunk, size=0, continues=False):
        if chunk == 'close':
            partial, self.kind, self.size = self.kind is not None, None, 0
            return 'discarded' if partial else 'closed'
        if self.kind is not None and chunk != self.kind:
            raise Fault('invalid_request', f'{chunk} chunk inside a {self.kind} message')
        self.size += size
        if self.size > self.limit:
            self.kind, self.size = None, 0
            return {'chunk': 'close', 'close_code': 1009}
        if continues:
            self.kind = chunk
            return 'fragment'
        self.kind, self.size = None, 0
        return 'message'


def deadline_ms(env, received_at_ms):
    """Time after which the receiver sends no reply to env."""
    timeout = env['payload'].get('timeout_ms')
    if timeout is None:
        timeout = EVENT_TIMEOUT_MS if env['operation'] == 'event' else None
    return None if timeout is None else received_at_ms + timeout


def late(env, received_at_ms, now_ms):
    end = deadline_ms(env, received_at_ms)
    return end is not None and now_ms >= end


def drain_budget_ms(drain_timeout_ms, timeout_ms, margin_ms=REPLY_MARGIN_MS):
    """How long a capability waits for in-flight work before it answers drain."""
    return max(0, min(drain_timeout_ms, timeout_ms) - margin_ms)


def stream_ack_timeout_ms(route):
    return route.get('timeout_ms', ROUTE_TIMEOUT_MS)


class Lifecycle:
    """Capability-side lifecycle of one generation on one connection."""

    def __init__(self, generation):
        self.generation, self.state = generation, 'bound'

    def apply(self, phase, generation):
        allowed, after = LIFECYCLE[phase]
        if generation != self.generation:
            raise Fault('conflict', f'lifecycle for generation {generation}, bound to {self.generation}')
        if self.state not in allowed:
            raise Fault('conflict', f'{phase} while {self.state}')
        if after is not None:
            self.state = after

    def admit(self, operation):
        """New http, rpc and event requests run only while serving."""
        if operation in ('http', 'rpc', 'event') and self.state != 'serving':
            raise Fault('unavailable', f'{operation} while {self.state}')

    def readmit(self):
        """ABI 1.1: the generation was re-adopted on a new connection after a
        controller restart. It continues in registered until the core sends
        serve again (or drain and unregister); its instance receipts stay."""
        if self.state not in ('registered', 'serving', 'draining'):
            raise Fault('conflict', f'readmit while {self.state}')
        self.state = 'registered'


def exchange_call(exchange):
    """What a capability SDK sends for a call made through a request it handles
    (exchange.call()): {'on_behalf_of': request_id} or {} for its own authority.

    exchange is {request_id, operation, principal?, answered?, fenced?, websocket?}.
    A request without a principal (an event, an auth none http request, an rpc
    without one) calls with the capability's own authority. A request with a
    principal calls on its behalf, and once it can no longer be named (answered,
    fenced, its socket closed or abandoned, its connection lost) the call is
    refused with denied. It never falls back to the capability's own authority.
    """
    if exchange['operation'] not in ('http', 'rpc') or 'principal' not in exchange:
        return {}
    if exchange.get('fenced'):
        raise Fault('denied', f'{exchange["request_id"]} was fenced')
    if 'websocket' in exchange:
        if exchange['websocket'] != 'open':
            raise Fault('denied', f'the socket of {exchange["request_id"]} is closed')
    elif exchange.get('answered'):
        raise Fault('denied', f'{exchange["request_id"]} is already answered')
    return {'on_behalf_of': exchange['request_id']}


class WebSocketAuthority:
    """Which WebSocket upgrades an rpc may name, on one side of the capability socket.

    An upgrade answered with 101 is nameable until the first close chunk of
    either direction arrives at that side: at the core, a close from the client
    or the capability; at the capability, a close frame from the core, when it
    is read, not when the application consumes it. Abandonment and connection
    loss end it too. A call that arrived before the close keeps its authority.
    """

    def __init__(self):
        self.open = {}

    def upgrade(self, stream, authority):
        self.open[stream] = authority

    def arrive(self, stream, chunk):
        if chunk == 'close':
            self.open.pop(stream, None)

    def end(self, stream):
        self.open.pop(stream, None)

    def name(self, stream):
        if stream not in self.open:
            raise Fault('denied', f'the socket of {stream} is closed')
        return self.open[stream]


def check_on_behalf_of(inflight, request_id, generation):
    """The core's check of rpc.on_behalf_of. Returns the authority to copy.

    inflight maps request IDs the core has in flight to the caller to
    {operation, generation, principal?, scopes?, session?, answered?, websocket?}.
    Allowed for an http or rpc request that carries a principal (an http
    request on an auth none route has none), in flight on the caller's
    generation and not yet answered. A WebSocket upgrade answered with 101
    (websocket: 'open') stays nameable while its socket is open, with the
    upgrade's own principal, scopes and session; from the first close in
    either direction (websocket: 'closed') it is denied.
    """
    row = inflight.get(request_id)
    if row is None or row['generation'] != generation:
        raise Fault('denied', f'{request_id} is not in flight on generation {generation}')
    if 'websocket' in row:
        if row['websocket'] != 'open':
            raise Fault('denied', f'the socket of {request_id} is closed')
    elif row.get('answered'):
        raise Fault('denied', f'{request_id} is already answered')
    if row['operation'] in ('http', 'rpc') and 'principal' not in row:
        raise Fault('denied', f'{request_id} carries no principal')
    if row['operation'] not in ('http', 'rpc'):
        raise Fault('denied', f'{row["operation"]} carries no principal')
    return {k: row[k] for k in ('principal', 'scopes', 'session') if k in row}


def route_rpc(caller, payload, providers):
    """Provider the core forwards a capability's rpc to.

    providers maps 'contract/major' to {capability, state, minor?}. The caller must
    require the contract, and the method if its requirement lists methods; a
    provider that is not serving is unavailable. A streamed rpc (ABI 1.1) to a
    provider that negotiated minor 0 is unsupported before dispatch; the core
    removes response_stream instead, so that provider answers inline.
    """
    key = (payload['contract'], payload['major'])
    check_call(caller, payload)
    provider = providers.get(f'{key[0]}/{key[1]}')
    if provider is None or provider['state'] != 'serving':
        raise Fault('unavailable', f'no serving provider of {key[0]}/{key[1]}')
    if payload.get('streamed') and provider.get('minor', 0) < 1:
        raise Fault('unsupported', f'{provider["capability"]} negotiated ABI 1.0 and takes no streamed rpc')
    return provider['capability']


def forwarded_rpc(payload, provider_minor):
    """The rpc payload the core forwards to a provider: response_stream removed for minor 0."""
    if provider_minor < 1:
        return {k: v for k, v in payload.items() if k != 'response_stream'}
    return dict(payload)


def read_launch_environment(environ=os.environ):
    """(socket address, launch handle) from a conventional workload backend.

    Both variables are removed once read so child processes do not inherit them.
    """
    try:
        return environ.pop(ENV_SOCKET), environ.pop(ENV_LAUNCH_HANDLE)
    except KeyError as error:
        raise Fault('unavailable', f'{error.args[0]} is not set') from None


class Connection:
    """Core side of one capability connection, enough to classify frames.

    handles maps launch handles to (capability, generation). With a host, the
    connection also applies the reconnect rules: one open connection per
    generation, and a generation the host has registered reconnects only with
    hello readmit (ABI 1.1).
    """

    def __init__(self, core_abi, handles, receipt_ttl_ms=600000, stream_window=8, manifest=None, host=None):
        self.core_abi, self.handles = core_abi, handles
        self.receipt_ttl_ms, self.stream_window = receipt_ttl_ms, stream_window
        self.manifest = manifest  # the bound capability's manifest, when known
        self.host = host
        self.bound = None
        self.minor = 0         # negotiated contract minor
        self.closed = False
        self.refused_hellos = 0
        # request_id -> operation the core sent: lifecycle:<phase>, http:<route kind>, rpc or rpc:stream
        self.outstanding = {}
        self.streams = {}      # stream id -> next seq from the capability
        self.stream_kinds = {}  # stream id -> 'http', 'websocket' or 'rpc', when known
        self.unacked = {}      # stream id -> frames from the capability not yet acknowledged

    def _response(self, env):
        """A response cannot be answered. One that matches no outstanding request
        is discarded; an invalid one fails its request with backend_unavailable."""
        if self.bound is None:
            raise Close('first frame must be hello')
        sent = self.outstanding.pop(env['request_id'], None)
        if sent is None:
            return 'discard', None
        operation, _, phase = sent.partition(':')
        try:
            check_envelope(env, self.minor)
            check_result(operation, env['result'], phase)
        except (Fault, ValidationError) as error:
            raise Fault('backend_unavailable', f'invalid response: {error}') from None
        ok = env['result'].get('Ok')
        if isinstance(ok, dict) and ok.get('streamed') is True and operation in ('http', 'rpc'):
            self.streams[env['request_id']] = 0
            self.stream_kinds[env['request_id']] = 'rpc' if operation == 'rpc' else 'http'
        if operation == 'http' and phase == 'websocket' and isinstance(ok, dict) and ok.get('status') == 101:
            self.streams[env['request_id']] = 0
            self.stream_kinds[env['request_id']] = 'websocket'
        return 'accept', env['result']

    def _hello(self, env):
        payload = env['payload']
        binding = self.handles.get(payload['launch_handle'])
        if binding is None:
            raise Fault('denied', 'unknown launch handle')
        binding = tuple(binding)
        readmit = payload.get('readmit')
        if readmit is not None and payload['contract']['minor'] < 1:
            raise Fault('invalid_request', 'hello readmit needs contract ABI 1.1')
        contract = negotiate(self.core_abi, payload['contract'])
        if self.manifest is not None and contract['minor'] < self.manifest['contract']['minor']:
            raise Fault('unsupported', f'the manifest declares contract minor {self.manifest["contract"]["minor"]}')
        host = self.host
        if readmit is not None and readmit['generation'] != binding[1]:
            raise Fault('denied', f'launch handle is bound to generation {binding[1]}')
        if host is not None:
            if any(c is not self and not c.closed and c.bound == binding for c in host.connections):
                raise Fault('conflict', f'generation {binding[1]} already has an open connection')
            registered = binding in host.registered
            if readmit is None and registered:
                raise Fault('conflict', f'generation {binding[1]} is registered; reconnect with readmit')
            if readmit is not None and not registered:
                raise Fault('conflict', f'generation {binding[1]} has no registration to readmit')
        elif readmit is not None:
            raise Fault('conflict', 'no registration record to readmit')
        self.bound, self.minor = binding, contract['minor']
        result = {'contract': contract, 'capability': binding[0], 'generation': binding[1],
                  'max_frame_bytes': MAX_FRAME_BYTES, 'receipt_ttl_ms': self.receipt_ttl_ms,
                  'stream_window': self.stream_window}
        if readmit is not None:
            result.update(readmitted=True, phase='registered', core_receipts=host.core_receipts)
        elif contract['minor'] >= 2:
            # Revision 5: every 1.2 hello result says whether the core still holds the
            # receipts of requests this generation sent before (a plain-hello reconnect).
            result['core_receipts'] = host.core_receipts if host is not None else 'kept'
        return 'accept', result

    def receive(self, data):
        """Classify one frame from the capability: ('accept', value) or ('discard', None).

        Raises Close, or Fault: for a request, the reply; for a response, the
        outcome of the request it answers.
        """
        if self.closed:
            raise Close('connection revoked')
        env, rest = read_frame(data)
        if rest:
            raise Close('bytes after frame')
        if envelope_kind(env, self.minor) == 'response':
            return self._response(env)
        try:
            check_envelope(env)
        except Discard:
            if self.bound is None:
                raise Close('first frame must be hello') from None
            return 'discard', None
        if self.bound is None:
            if env['operation'] != 'hello':
                raise Close('first frame must be hello')
            # Revision 5: a refused hello leaves the connection open and unbound, so a
            # worker on a pre-connected socket can offer a lower minor on it. The core
            # answers at most MAX_HELLO_ATTEMPTS refused hellos, then closes after the reply.
            try:
                return self._hello(env)
            except Fault:
                self.refused_hellos += 1
                if self.refused_hellos >= MAX_HELLO_ATTEMPTS:
                    self.closed = True
                raise
        if env['operation'] == 'hello':
            raise Fault('invalid_request', 'hello after negotiation')
        check_request(env, 'capability')
        check_abi(env, self.minor)
        p = env['payload']
        check_stream_id(env, set(self.streams) | set(self.stream_kinds))
        if self.manifest is not None and env['operation'] == 'rpc':
            check_call(self.manifest, p)
        if self.manifest is not None and env['operation'] == 'event' and not any(
                (t['topic'], t['major']) == (p['topic'], p['major']) for t in self.manifest['events']['publish']):
            raise Fault('denied', f'{p["topic"]}/{p["major"]} is not in events.publish')
        if env['operation'] == 'rpc' and p.get('streamed'):
            self.streams[env['request_id']] = 0
            self.stream_kinds[env['request_id']] = 'rpc'
        if env['operation'] == 'stream':
            stream = p['stream']
            if stream not in self.streams:
                raise Fault('not_found', f'no open stream {stream}')
            if p['seq'] != self.streams[stream]:
                raise Fault('invalid_request', f'stream {stream} expected seq {self.streams[stream]}')
            kind = self.stream_kinds.get(stream)
            if kind in ('http', 'rpc') and p['chunk'] in ('text', 'binary'):
                raise Fault('invalid_request', f'{p["chunk"]} chunk on a {kind} body stream')
            if kind in ('http', 'rpc') and 'continues' in p:
                raise Fault('invalid_request', 'continues is for WebSocket messages')
            if kind == 'websocket' and p['chunk'] == 'data':
                raise Fault('invalid_request', 'data chunk on a WebSocket stream')
            # A close chunk may exceed the window by one, so a stalled stream can still be ended.
            if p['chunk'] != 'close' and self.unacked.get(stream, 0) >= self.stream_window:
                raise Fault('resource_exhausted', f'stream {stream} has {self.stream_window} unacknowledged frames')
            self.streams[stream] += 1
            self.unacked[stream] = self.unacked.get(stream, 0) + 1
            if p['chunk'] == 'close':
                del self.streams[stream]
                self.stream_kinds.pop(stream, None)
        return 'accept', env


class Host:
    """The core's launch handles and connections for capability generations.

    registered records the generations that reached register; the workload
    backend keeps it, with the launch handles, across a controller restart so
    that running workers can be readmitted (ABI 1.1). core_receipts says
    whether the core's own receipts survived the restart.
    """

    def __init__(self, core_abi, handles, **options):
        self.core_abi, self.handles, self.options = core_abi, dict(handles), options
        self.connections = []
        self.registered = set()
        self.core_receipts = 'kept'

    def connect(self):
        connection = Connection(self.core_abi, self.handles, host=self, **self.options)
        self.connections.append(connection)
        return connection

    def issue(self, handle, capability, generation):
        self.handles[handle] = (capability, generation)

    def register(self, capability, generation):
        self.registered.add((capability, generation))

    def restart(self, receipts_persisted=False):
        """The controller restarts: every connection is lost; the recorded handles and
        registrations survive; the core's receipts survive only if it persisted them."""
        for connection in self.connections:
            connection.closed = True
        self.core_receipts = 'kept' if receipts_persisted else 'lost'

    def unregister(self, capability, generation):
        """Revoke the generation's launch handles and close its connections."""
        for handle in [h for h, b in self.handles.items() if tuple(b) == (capability, generation)]:
            del self.handles[handle]
        self.registered.discard((capability, generation))
        for connection in self.connections:
            if connection.bound is not None and tuple(connection.bound) == (capability, generation):
                connection.closed = True


class StreamSender:
    """Sender side of one stream: at most window unacknowledged frames, each
    acknowledged within ack_timeout_ms or the stream is abandoned."""

    def __init__(self, window, ack_timeout_ms):
        self.window, self.ack_timeout_ms = window, ack_timeout_ms
        self.seq, self.unacked = 0, {}

    def send(self, chunk, now_ms):
        """seq of the frame sent, or 'blocked' when the window is full. A close is never blocked."""
        if chunk != 'close' and len(self.unacked) >= self.window:
            return 'blocked'
        self.unacked[self.seq] = now_ms
        self.seq += 1
        return self.seq - 1

    def ack(self, seq):
        self.unacked.pop(seq, None)

    def check(self, now_ms):
        """'ok', or 'abandon' once a frame has waited ack_timeout_ms for its acknowledgement."""
        if any(now_ms - sent >= self.ack_timeout_ms for sent in self.unacked.values()):
            return 'abandon'
        return 'ok'


class BodySink:
    """Receiver of request bodies. A stream whose exchange was replayed or
    already answered is drained: its frames are acknowledged and dropped."""

    def __init__(self):
        self.streams = {}  # stream id -> [next seq, 'consume' or 'drop']

    def open(self, stream):
        self.streams[stream] = [0, 'consume']

    def drop(self, stream):
        if stream in self.streams:
            self.streams[stream][1] = 'drop'

    def receive(self, payload):
        """'consume' or 'drop'; both are acknowledged with {"Ok": {}}."""
        row = self.streams.get(payload['stream'])
        if row is None:
            raise Fault('not_found', f'no open stream {payload["stream"]}')
        if payload['seq'] != row[0]:
            raise Fault('invalid_request', f'expected seq {row[0]}')
        row[0] += 1
        if payload['chunk'] == 'close':
            del self.streams[payload['stream']]
        return row[1]


def request_digest(env, version=DIGEST_VERSION):
    """Identity of a request for retry. Key order and the remaining timeout do not count.

    v2 (revision 5): SHA-256 of the exact canonical JSON of {operation, payload}
    without timeout_ms. v1 (draft 1 to revision 4) used RFC 8785, which writes
    numbers as doubles, so two requests differing only in an integer beyond
    2^53 - 1 shared a digest; it is kept only to compare receipts recorded before."""
    payload = {k: v for k, v in env['payload'].items() if k != 'timeout_ms'}
    value = {'operation': env['operation'], 'payload': payload}
    if version == 'v1':
        return hashlib.sha256(canonical(value)).hexdigest()
    if version != 'v2':
        raise ValueError(f'unknown digest version {version!r}')
    return hashlib.sha256(canonical_exact(value)).hexdigest()


_PENDING = object()


def receipt_scope(env, instance, connection):
    """Lifecycle receipts belong to one connection; rpc, event and http
    receipts to the capability instance, across its connections."""
    return ('connection', connection) if env['operation'] == 'lifecycle' else ('instance', instance)


def replayable(result):
    """A streamed response cannot be replayed; its retry learns only that it ran."""
    ok = result.get('Ok') if isinstance(result, dict) else None
    if isinstance(ok, dict) and ok.get('streamed'):
        return {'Err': 'uncertain'}
    return result


class Receipts:
    """Receiver-side receipts: one execution per request_id and scope within the TTL.

    begin starts or finds an execution; commit records its result whenever it
    finishes, even after the sender's deadline; cancel drops a receipt only
    if the work started no effect, and otherwise records uncertain.

    Each row records its digest version. New rows use DIGEST_VERSION (v2). A row
    restored from before revision 5 keeps v1 and is compared under v1; when the
    digests match but the retry holds a number v1 does not write exactly
    (exact_in_v1), the receiver cannot tell a retry from a collision and answers
    uncertain instead of replaying.
    """

    def __init__(self, ttl_ms):
        self.ttl_ms, self.rows = ttl_ms, {}

    def _expire(self, now_ms):
        for key in [k for k, row in self.rows.items() if row[2] is not None and now_ms >= row[2]]:
            del self.rows[key]

    @staticmethod
    def _matches(row, env):
        version, digest = row[0]
        return request_digest(env, version) == digest

    def begin(self, env, now_ms, scope=None):
        """('run', None), ('wait', None) while the first execution runs, or ('replay', result)."""
        self._expire(now_ms)
        key = (scope, env['request_id'])
        row = self.rows.get(key)
        if row is None:
            self.rows[key] = [(DIGEST_VERSION, request_digest(env)), _PENDING, None]
            return 'run', None
        if not self._matches(row, env):
            return 'replay', {'Err': 'conflict'}
        if row[1] is _PENDING:
            return 'wait', None
        if row[0][0] != DIGEST_VERSION and not exact_in_v1(env['payload']):
            return 'replay', {'Err': 'uncertain'}
        return 'replay', replayable(row[1])

    def restore(self, env, result, expires_ms, version='v1', scope=None):
        """A committed receipt read back from persistent state, recorded under version."""
        self.rows[(scope, env['request_id'])] = [(version, request_digest(env, version)), result, expires_ms]

    def commit(self, env, result, now_ms, scope=None):
        self.rows[(scope, env['request_id'])] = [(DIGEST_VERSION, request_digest(env)), result, now_ms + self.ttl_ms]

    def cancel(self, env, now_ms, effect_started, scope=None):
        if effect_started:
            self.commit(env, {'Err': 'uncertain'}, now_ms, scope)
        else:
            self.rows.pop((scope, env['request_id']), None)

    def finish(self, env, result, now_ms, scope=None):
        """A handler returned: 'recorded' if its execution is still pending, else
        'discarded'. A handler that returns after its work was cancelled, by the
        late-work cap or any fence (drain budget, unregister, a worker giving up
        after connection loss), does not replace the uncertain receipt, and does
        not create one where the cancellation dropped it (no effect had started)."""
        self._expire(now_ms)
        row = self.rows.get((scope, env['request_id']))
        if row is None or row[1] is not _PENDING or not self._matches(row, env):
            return 'discarded'
        self.commit(env, result, now_ms, scope)
        return 'recorded'

    def submit(self, env, now_ms, execute, scope=None):
        """Run to completion: return (result, executed)."""
        state, value = self.begin(env, now_ms, scope)
        if state != 'run':
            return value, False
        result = execute(env)
        self.commit(env, result, now_ms, scope)
        return result, True


def route_needs_receipt(route):
    """Whether an http request on route keeps a receipt. The WebSocket check comes
    first: an upgrade never keeps one, even on an auth none route, which is a
    write route for local policy. Otherwise write- and admin-class routes do."""
    if route['kind'] == 'websocket':
        return False
    return route_class(route) != 'read'


def needs_receipt(env, docs):
    """rpc, event, lifecycle and write- or admin-class http (an auth none route
    has the class of its methods). A WebSocket upgrade never keeps a receipt.
    docs is the set the core resolves the path in; a capability passes its own
    manifest's route through needs_receipt_for."""
    op = env['operation']
    if op == 'http':
        found = _payload_route(docs, env['payload'])
        return not found or found[1] is None or route_needs_receipt(found[1])
    if op == 'lifecycle' and env['payload'].get('phase') == 'ping':
        return False  # the liveness probe has no effect and keeps no receipt
    return op in ('rpc', 'event', 'lifecycle')


def needs_receipt_for(env, manifest):
    """needs_receipt for a request the core forwarded to manifest's capability,
    looking the route up by its ID in that capability (route IDs are per capability)."""
    if env['operation'] != 'http':
        return needs_receipt(env, [])
    route = next((r for r in manifest['routes'] if r['id'] == env['payload']['route']), None)
    return route is None or route_needs_receipt(route)


class Fence:
    """Generation fencing for one capability across a hot update."""

    def __init__(self, generation):
        self.current, self.draining, self.deadline = generation, None, None
        self.inflight = {}  # request_id -> generation

    def dispatch(self, request_id):
        self.inflight[request_id] = self.current
        return self.current

    def swap(self, generation, now_ms, drain_timeout_ms):
        if generation <= self.current:
            raise ValueError('generations only increase')
        self.draining, self.deadline = self.current, now_ms + drain_timeout_ms
        self.current = generation

    def expire(self, now_ms):
        """Resolve requests still held by a draining generation past its deadline as uncertain."""
        if self.draining is None or now_ms < self.deadline:
            return {}
        return self.drained()

    def drained(self):
        """The draining generation answered drain: requests it still holds were
        fenced by the capability and resolve as uncertain now."""
        if self.draining is None:
            return {}
        lost = {r: 'uncertain' for r, g in self.inflight.items() if g == self.draining}
        for request_id in lost:
            del self.inflight[request_id]
        self.draining = self.deadline = None
        return lost

    def reply(self, generation, request_id, now_ms):
        self.expire(now_ms)
        if self.inflight.get(request_id) != generation:
            return 'discard'
        del self.inflight[request_id]
        return 'accept'


# Request bodies, late work, inbound order and effect signals.

def request_body_end(close_code, received_bytes=None, declared_bytes=None):
    """How a close chunk ends a streamed HTTP request body.

    'complete': close without a code, and no declared content-length or
    exactly that many bytes received. 'too_large': close 1009 (answer HTTP 413).
    'aborted': any other close code (1011, 1000, 1001, 4000, ...) or a close
    without a code before the declared length. An aborted request that has
    not been answered is answered {"Err": "uncertain"}, which is its receipt.
    """
    if close_code == 1009:
        return 'too_large'
    if close_code is not None:
        return 'aborted'
    if declared_bytes is not None and received_bytes != declared_bytes:
        return 'aborted'
    return 'complete'


ABORTED_BODY_RESULT = {'Err': 'uncertain'}


def late_work_limit_ms(env, received_at_ms, drain_timeout_ms):
    """Time by which receipted work past its deadline is cancelled: the deadline
    plus the capability's lifecycle.drain_timeout_ms (default 30000)."""
    end = deadline_ms(env, received_at_ms)
    return None if end is None else end + drain_timeout_ms


def late_work(env, received_at_ms, now_ms, drain_timeout_ms=30000):
    """'reply' before the deadline; 'finish' past it (no reply, the result becomes
    the receipt); 'cancel' at late_work_limit_ms, after which the receiver
    cancels the work and its receipt follows the cancellation rules."""
    if not late(env, received_at_ms, now_ms):
        return 'reply'
    if now_ms < late_work_limit_ms(env, received_at_ms, drain_timeout_ms):
        return 'finish'
    return 'cancel'


def response_stream(env, received_at_ms, now_ms, drain_timeout_ms=30000, kind='http'):
    """A streamed response (http body or, ABI 1.1, rpc) still running after its answer.

    'stream' until the request's late-work limit (deadline + drain_timeout_ms),
    then 'cancel': the sender ends the body with close 1011 and the receipt, if
    the request keeps one, is uncertain; the core aborts the client response at
    the same limit. A WebSocket (kind 'websocket') is not capped: it lasts until
    a close, abandonment or connection loss.
    """
    if kind == 'websocket':
        return 'stream'
    limit = late_work_limit_ms(env, received_at_ms, drain_timeout_ms)
    return 'stream' if limit is None or now_ms < limit else 'cancel'


class Liveness:
    """The core's liveness probe of one connection (revision 4).

    Every interval_ms the core sends lifecycle ping (ABI 1.1; health on a 1.0
    connection) with timeout_ms = timeout_ms. A probe without a reply by its
    deadline is a miss; a reply clears the count. PING_MISSES consecutive misses
    make the connection 'hung': the core stops dispatching to the generation,
    resolves its outstanding requests as uncertain, closes the connection and
    has the workload backend fence the worker before any replacement starts.
    """

    def __init__(self, minor, interval_ms=PING_INTERVAL_MS, timeout_ms=PING_TIMEOUT_MS, misses=PING_MISSES):
        self.phase = 'ping' if minor >= 1 else 'health'
        self.interval_ms, self.timeout_ms, self.limit = interval_ms, timeout_ms, misses
        self.misses, self.pending = 0, None

    def send(self, now_ms):
        """Send a probe now; returns its phase and timeout_ms."""
        self.pending = now_ms + self.timeout_ms
        return {'phase': self.phase, 'timeout_ms': self.timeout_ms}

    def reply(self, now_ms):
        if self.pending is not None and now_ms < self.pending:
            self.misses, self.pending = 0, None

    def check(self, now_ms):
        """'ok', 'miss' (a probe passed its deadline) or 'hung'."""
        if self.pending is not None and now_ms >= self.pending:
            self.misses, self.pending = self.misses + 1, None
            return 'hung' if self.misses >= self.limit else 'miss'
        return 'hung' if self.misses >= self.limit else 'ok'


# Leases: delivery, fencing epochs and the hot-update hand-off (revision 4).

LEASE_FIELDS = {'storage': 'path', 'device': 'path', 'setting': 'name', 'secret': 'handle', 'port': 'address',
                'network': 'egress', 'host-network': 'handle', 'host-service': 'handle'}
NO_OVERLAP_KINDS = frozenset({'storage', 'device', 'port', 'host-network', 'host-service'})


def lease_overlap(lease):
    """'forbid' or 'allow': whether two generations may hold the lease at once. Exclusive
    storage, device, port and host leases forbid overlap unless the manifest says allow."""
    if 'overlap' in lease:
        return lease['overlap']
    return 'forbid' if lease['use'] == 'exclusive' and lease['kind'] in NO_OVERLAP_KINDS else 'allow'


def check_lease_grants(manifest, leases, minor=1):
    """The capability's check of lifecycle register leases (ABI 1.1): one grant for every
    lease request of the manifest and nothing else, of the requested kind, with that
    kind's field and no other, and an epoch exactly on exclusive leases. invalid_request
    otherwise, answered before the register handler runs."""
    want = {r['id']: r for r in manifest['resources']}
    if leases is None:
        # Revision 5: on a 1.1 connection register always carries leases when the
        # manifest has resources; absent means none were delivered.
        if want:
            raise Fault('invalid_request', f'register without leases; the manifest requests {sorted(want)}')
        return
    ids = [g['id'] for g in leases]
    if sorted(ids) != sorted(want) or len(set(ids)) != len(ids):
        raise Fault('invalid_request', f'register grants {sorted(ids)}, the manifest requests {sorted(want)}')
    for grant in leases:
        request = want[grant['id']]
        if grant['kind'] != request['kind']:
            raise Fault('invalid_request', f'lease {grant["id"]} granted as {grant["kind"]}, requested {request["kind"]}')
        field = LEASE_FIELDS[grant['kind']]
        extra = set(grant) - {'id', 'kind', 'epoch', 'enforcement', field}
        if field not in grant or extra:
            raise Fault('invalid_request', f'lease {grant["id"]} ({grant["kind"]}) carries {field} and nothing else')
        if ('epoch' in grant) != (request['use'] == 'exclusive'):
            raise Fault('invalid_request', f'lease {grant["id"]}: an epoch exactly on exclusive leases')
        if grant['kind'] == 'network' and minor >= 2 and 'enforcement' not in grant:
            raise Fault('invalid_request', f'lease {grant["id"]}: an ABI 1.2 network grant reports enforcement')
        if 'enforcement' in grant and (grant['kind'] != 'network' or minor < 2):
            raise Fault('invalid_request', f'lease {grant["id"]}: enforcement is for ABI 1.2 network grants')
        for d in grant.get('egress', []):
            if 'cidr' in d:
                if minor < 2:
                    raise Fault('invalid_request', f'lease {grant["id"]}: an egress range needs ABI 1.2')
                try:
                    check_egress_range(f'lease {grant["id"]}', d)
                except ValueError as error:
                    raise Fault('invalid_request', str(error)) from None


class LeaseTable:
    """A lease provider's view of exclusive resources and their fencing epochs.

    grant gives the resource to a holder with the next epoch; the epoch only
    increases. A resource that forbids overlap is granted only after the
    previous holder released it (or was fenced). write checks the epoch the
    holder presents: a stale or wrong one is conflict and changes nothing.
    """

    def __init__(self):
        self.rows = {}  # resource -> {'epoch', 'holder' or None}

    def grant(self, resource, holder, overlap='forbid'):
        row = self.rows.setdefault(resource, {'epoch': 0, 'holder': None})
        if row['holder'] not in (None, holder) and overlap == 'forbid':
            raise Fault('conflict', f'{resource} is held by {row["holder"]}')
        row['epoch'] += 1
        row['holder'] = holder
        return row['epoch']

    def release(self, resource, holder):
        row = self.rows.get(resource)
        if row is not None and row['holder'] == holder:
            row['holder'] = None

    def fence(self, resource):
        """Revoke the holder without its cooperation (it is hung or gone)."""
        row = self.rows.get(resource)
        if row is not None:
            row['holder'] = None

    def write(self, resource, holder, epoch):
        row = self.rows.get(resource)
        if row is None or row['holder'] != holder or row['epoch'] != epoch:
            raise Fault('conflict', f'{resource}: epoch {epoch} of {holder} is not current')
        return 'ok'


def update_plan(manifest):
    """How the core runs a hot update of the capability, as a list of steps.

    'overlap' (A4 hot update): N+1 registers and passes health while N serves,
    then the route table swaps and N drains. 'handoff' when any lease forbids
    overlap: N+1 starts and binds without leases, the core stops dispatching to
    N (new requests answered unavailable), N drains and is unregistered and its
    leases released, the epochs increment, N+1 is registered with them, passes
    health and serves. From the stop to serve the capability is unavailable;
    that window is expected. A failed health rolls back by granting the leases to
    a new generation of the old version.
    """
    if any(lease_overlap(lease) == 'forbid' for lease in manifest['resources']):
        return ['handoff', ['start N+1', 'hello N+1', 'stop dispatch to N', 'drain N', 'unregister N',
                            'release leases', 'increment epochs', 'register N+1 with leases', 'health N+1',
                            'serve N+1']]
    return ['overlap', ['start N+1', 'hello N+1', 'register N+1 with leases', 'health N+1', 'swap routes',
                        'drain N', 'unregister N', 'release leases of N']]


# The HTTP edge: what it removes, adds and answers itself (revision 4).

CREDENTIAL_HEADERS = frozenset({'authorization', 'cookie', 'proxy-authorization', 'x-ozma-client-cert'})
HOP_BY_HOP = frozenset({'connection', 'keep-alive', 'proxy-connection', 'te', 'trailer', 'transfer-encoding',
                        'upgrade'})


def connection_listed(headers):
    """Header names a connection header lists, which are hop-by-hop too (RFC 9110 7.6.1)."""
    return {token.strip().lower() for name, value in headers if name.lower() == 'connection'
            for token in value.split(',') if token.strip()}


def edge_request_headers(headers):
    """Headers the edge forwards from a client request. Credential headers (and a
    client-supplied x-ozma-client-cert), hop-by-hop headers, headers the connection
    header lists (revision 5) and names starting with ozma- are removed on every
    route; names are lowercased. Credentials reach a capability only as context."""
    out = []
    listed = connection_listed(headers)
    for name, value in headers:
        name = name.lower()
        if name in CREDENTIAL_HEADERS or name in HOP_BY_HOP or name in listed or name.startswith('ozma-'):
            continue
        out.append([name, value])
    return out


def edge_query(query, route):
    """The forwarded query: on a websocket route the edge authenticates the upgrade by a
    token query parameter (a browser cannot set authorization there) and removes it.
    On an http route token is an ordinary parameter and is not a credential."""
    if route['kind'] != 'websocket':
        return query
    return '&'.join(p for p in query.split('&') if p and p.split('=', 1)[0] != 'token')


def _cookie_deletion(attrs, now):
    """A set-cookie that deletes its cookie: Max-Age zero or negative, or an Expires
    date before now."""
    from email.utils import parsedate_to_datetime
    max_age = attrs.get('max-age')
    if max_age is not None and max_age.lstrip('-').isdigit():
        return int(max_age) <= 0
    if 'expires' in attrs:
        try:
            return parsedate_to_datetime(attrs['expires']).timestamp() < (time.time() if now is None else now)
        except (TypeError, ValueError):
            return False
    return False


def set_cookie_allowed(value, names, plain_http=False, insecure=False, now=None):
    """Whether the edge forwards one set-cookie header: a name the capability may set,
    no Domain (host-only), and either a deletion (revision 5: Max-Age <= 0 or a past
    Expires; it carries no value to plant, so its flags are not checked) or HttpOnly,
    SameSite Lax or Strict, and Secure. Secure may be missing only on a response to
    a request the edge received over plain http (no TLS) on a route local policy
    lists under set_cookie_insecure (insecure)."""
    parts = [p.strip() for p in value.split(';')]
    name = parts[0].split('=', 1)[0].strip()
    attrs = {}
    for part in parts[1:]:
        key, _, val = part.partition('=')
        attrs[key.strip().lower()] = val.strip()
    if name not in names or 'domain' in attrs:
        return False
    if _cookie_deletion(attrs, now):
        return True
    secure = 'secure' in attrs or (plain_http and insecure)
    return secure and 'httponly' in attrs and attrs.get('samesite', '').lower() in ('lax', 'strict')


def edge_response_headers(capability, route_id, headers, policy=None, plain_http=False, now=None):
    """Headers the edge forwards from a capability's http result.

    Hop-by-hop headers and ozma- headers (instructions to the edge, such as
    ozma-node-forward, acted on by the core and never forwarded) are removed.
    set-cookie is removed except on routes local policy set_cookie lists for the
    capability, where set_cookie_allowed decides per header against
    set_cookie_names. content-length is the edge's own.
    """
    policy = policy or {}
    listed = route_id in policy.get('set_cookie', {}).get(capability, [])
    insecure = route_id in policy.get('set_cookie_insecure', {}).get(capability, [])
    names = policy.get('set_cookie_names', {}).get(capability, [])
    hop = connection_listed(headers)
    out = []
    for name, value in headers:
        if name in HOP_BY_HOP or name in hop or name.startswith('ozma-') or name == 'content-length':
            continue
        if name == 'set-cookie' and not (listed and set_cookie_allowed(value, names, plain_http, insecure, now)):
            continue
        out.append([name, value])
    return out


REDACTED = '<redacted>'


def edge_credentials(route, headers, query):
    """The ABI 1.6 edge result: all present credentials, sanitized headers/query.

    Credentials preserve declaration order. Every declared source is removed
    from the forwarded request even when absent or unused. A bearer source
    whose value lacks the Bearer scheme counts as absent. Repeated values for
    one source contribute only the first matching value, as in ABI 1.2.
    """
    declared = route['credential']
    found = []
    names = {s['name'] for s in declared['sources'] if s['in'] == 'header'}
    params = {s['name'] for s in declared['sources'] if s['in'] == 'query'}
    pairs = [p for p in query.split('&') if p]
    for source in declared['sources']:
        if source['in'] == 'header':
            for name, value in headers:
                if name.lower() != source['name']:
                    continue
                value = value.strip()
                if source.get('scheme') == 'bearer':
                    scheme, _, token = value.partition(' ')
                    value = token.strip() if scheme.lower() == 'bearer' else ''
                if value:
                    found.append({'kind': declared['kind'], 'in': 'header', 'name': source['name'], 'value': value})
                break
        else:
            for pair in pairs:
                key, _, value = pair.partition('=')
                if key == source['name'] and value:
                    from urllib.parse import unquote
                    found.append({'kind': declared['kind'], 'in': 'query', 'name': key, 'value': unquote(value)})
                    break
    out_headers = [[n.lower(), v] for n, v in headers if n.lower() not in names]
    out_query = '&'.join(p for p in pairs if p.partition('=')[0] not in params)
    return found, out_headers, out_query


def edge_credential(route, headers, query):
    """The ABI 1.2 compatibility view: the first credential, headers, query."""
    credentials, out_headers, out_query = edge_credentials(route, headers, query)
    return (credentials[0] if credentials else None), out_headers, out_query


def _cookie_values(headers, name):
    """The values of cookie name across every cookie header, in order (HTTP/2
    may split the cookie into several fields). An empty value counts as absent."""
    values = []
    for header, value in headers:
        if header.lower() != 'cookie':
            continue
        for pair in value.split(';'):
            key, sep, v = pair.strip().partition('=')
            if sep and key == name and v.strip():
                values.append(v.strip())
    return values


def edge_optional_session(route, headers, sessions):
    """The context members the edge adds on a route with browser_session optional
    (ABI 1.4), from the request headers before it removes the cookie; {} on any
    other route. Never an edge status: the route is not answered 401 or 403 for a
    missing or invalid session.

    sessions is the core's session store: cookie value -> {user, scopes, session},
    scopes being the user's current grant and session the core's reference to the
    session, as on a browser_session route. No ozma_session: {}. One value (or several
    equal ones) naming a session with at least one scope: the user principal,
    scopes, session and auth_method browser_session. Otherwise (unknown, expired
    or revoked session, a user without scopes, or several different values):
    {"auth_failed": true}. authorization neither suppresses nor replaces the
    session: on an auth none route it is never a controller credential, and a
    declared credential source is taken separately (edge_credential)."""
    if not optional_session(route):
        return {}
    values = _cookie_values(headers, SESSION_COOKIE)
    if not values:
        return {}
    record = sessions.get(values[0]) if len(set(values)) == 1 else None
    if record is None or not record.get('scopes'):
        return {'auth_failed': True}
    return {'principal': {'kind': 'user', 'id': record['user']}, 'scopes': list(record['scopes']),
            'session': record['session'], 'auth_method': 'browser_session'}


# Object permissions (revision 8): the core's evaluation of one object's
# permissions. acl is {owner, grants: [{grantee: {kind, id}, actions, expires_at_ms?}]};
# who is {principal: {kind, id}, scopes, role?}, the caller of the request the
# capability checks for (role is the core's user role, for user principals).

def _grantee_matches(grantee, who):
    principal = who['principal']
    if grantee['kind'] == 'role':
        return principal['kind'] == 'user' and who.get('role') == grantee['id']
    return grantee == {'kind': principal['kind'], 'id': principal['id']}


def object_allows(declared, acl, who, action, now_ms):
    """Why who may perform action on the object, or None (denied).

    declared is the actions the provider's manifest declares for the object's type;
    an undeclared action is invalid_request, never a denial. An admin may do
    everything ('admin'); the owner may do everything ('owner'); otherwise a grant
    matching the principal, or a role grant matching a user's role, that lists
    the action and has not expired ('grant'). Read scope alone gives nothing: a
    read principal without a grant does not see another principal's object. The
    route scope is the floor and is checked by the edge before this."""
    if action not in declared:
        raise Fault('invalid_request', f'action {action} is not declared for this object type')
    if 'admin' in who.get('scopes', []):
        return 'admin'
    principal = who['principal']
    if acl['owner'] == {'kind': principal['kind'], 'id': principal['id']}:
        return 'owner'
    for grant in acl['grants']:
        if (_grantee_matches(grant['grantee'], who) and action in grant['actions']
                and grant.get('expires_at_ms', now_ms + 1) > now_ms):
            return 'grant'
    return None


def object_change_grant(declared, acl, who, grantee, actions, now_ms, expires_at_ms=None):
    """The object's acl after who sets grantee's actions (an empty list revokes the
    grantee's grant), or Fault. Owner and admins may grant any declared action,
    share included. A grantee holding share may grant or revoke only actions it
    holds itself, never share, and never change a grant that holds share. Nobody
    grants to the owner. At most 64 grants: resource_exhausted beyond."""
    for action in actions:
        if action not in declared:
            raise Fault('invalid_request', f'action {action} is not declared for this object type')
    if len(set(actions)) != len(actions):
        raise Fault('invalid_request', 'actions are repeated')
    if grantee['kind'] not in GRANTEE_KINDS:
        raise Fault('invalid_request', f'grantee kind {grantee["kind"]} is not one of {GRANTEE_KINDS}')
    if grantee == acl['owner']:
        raise Fault('invalid_request', 'the owner holds every action already')
    if expires_at_ms is not None and expires_at_ms <= now_ms:
        raise Fault('invalid_request', 'expires_at_ms is in the past')
    how = object_allows(declared, acl, who, SHARE_ACTION, now_ms) if SHARE_ACTION in declared else (
        'admin' if 'admin' in who.get('scopes', []) else
        'owner' if acl['owner'] == {'kind': who['principal']['kind'], 'id': who['principal']['id']} else None)
    if how is None:
        raise Fault('denied', 'only the owner, an admin or a holder of share may change grants')
    current = next((g for g in acl['grants'] if g['grantee'] == grantee), None)
    if how == 'grant':
        held = {a for a in declared if object_allows(declared, acl, who, a, now_ms)}
        touched = set(actions) | set(current['actions'] if current else [])
        if SHARE_ACTION in touched or set(actions) - held or (current and set(current['actions']) - held):
            raise Fault('denied', 'a share holder changes only grants of actions it holds, never share')
    grants = [g for g in acl['grants'] if g['grantee'] != grantee]
    if actions:
        grant = {'grantee': dict(grantee), 'actions': sorted(actions)}
        if expires_at_ms is not None:
            grant['expires_at_ms'] = expires_at_ms
        grants.append(grant)
        if len(grants) > MAX_OBJECT_GRANTS:
            raise Fault('resource_exhausted', f'an object has at most {MAX_OBJECT_GRANTS} grants')
    return {'owner': acl['owner'], 'grants': grants}


def log_view(env):
    """Redact singular and plural credential values from any logged frame."""
    import copy
    view = copy.deepcopy(env)
    credential = view.get('payload', {}).get('context', {}).get('credential')
    if credential is not None:
        credential['value'] = REDACTED
    for credential in view.get('payload', {}).get('context', {}).get('credentials', []):
        credential['value'] = REDACTED
    return view


NODE_TOKEN_REJECTED = {'detail': {'code': 'node_credential_rejected',
                                  'message': 'The node rejected the controller credential'}}


def forward_inspect(node, limit=FORWARD_INSPECT_BYTES):
    """The JSON document the edge reads from a node error body, or None.

    The edge buffers at most limit bytes (64 KiB) of the body to decide. A body
    that is larger (by its content-length, or as it arrives), carries a
    content-encoding other than identity, or is not strict JSON (duplicate keys,
    NaN, Infinity, invalid UTF-8, number tokens over 1024 characters) is not a
    document: it is neither typed nor a detail document. node['body'] is the body
    as text; node['json'] stands for a decoded document within the limit (the
    revision 5 vectors)."""
    if 'json' in node:
        return node['json']
    if 'body' not in node:
        return None
    for name, value in node.get('headers', []):
        name, value = name.lower(), value.strip()
        if name == 'content-encoding' and value.lower() != 'identity':
            return None
        if name == 'content-length' and (not value.isdigit() or int(value) > limit):
            return None
    data = node['body'].encode('utf-8')
    if len(data) > limit:
        return None
    try:
        return strict_loads(data)
    except Close:
        return None


# Revision 8: a node answer whose content type the route does not allow.
NODE_CONTENT_TYPE_REJECTED = {'detail': {'code': 'node_content_type_rejected',
                                         'message': 'The node answered with a content type this route does not allow'}}
# Statuses that carry no content: no content type is checked or passed (revision 8).
NO_CONTENT_STATUSES = frozenset({204, 304})
NOSNIFF = ['x-content-type-options', 'nosniff']


def node_media_type(headers):
    """The node response's media type for forward.content_types (revision 8): the
    value of its one content-type field before the first ';', without surrounding
    spaces and tabs, ASCII-lowercased. None when there is no such field or several."""
    values = [v for n, v in headers if n.lower() == 'content-type']
    if len(values) != 1:
        return None
    return values[0].split(';', 1)[0].strip(' \t').lower() or None


def edge_forward(route, node):
    """What the edge sends the client when a capability answers with
    ozma-node-forward (ABI 1.2 route forward; the default policy for routes without
    one): (status, headers, body), body 'node' for the node's bytes or a JSON value.

    node is {'unreachable': True} or {status, headers, json? | body?} (see
    forward_inspect). A node 401 or 403 never reaches the client as 401 or
    403, which it would take for its own credential failure: it is 502
    node_credential_rejected under either errors mode, whatever pass_typed says.
    Under errors map a node error whose status a pass_typed matcher lists and whose
    document its body predicate accepts (ABI 1.3) passes with its status and bytes
    and the kept and added headers; then a document with a detail member keeps
    its status as {"detail": ...}; anything else is 502.

    Revision 8, every ABI: a passed typed document is strict JSON the edge has
    read, so it is sent as content-type application/json; neither a kept node
    content-type nor a headers.add content-type applies to it.

    Revision 8, ABI 1.5 forward.content_types: every node body the edge passes
    other than a typed document (a success, or a relayed error under errors
    relay) must have one content-type whose media type is listed; the edge sends
    the listed value, without the node's parameters, and answers anything else
    502 node_content_type_rejected without the node's body. 204 and 304 carry no
    content and pass without a content type. Every answer on such a route,
    the edge's own included, carries x-content-type-options: nosniff."""
    policy = route.get('forward', {})
    keep = policy.get('headers', {}).get('keep', FORWARD_HEADERS_DEFAULT)
    add = policy.get('headers', {}).get('add', {})
    types = policy.get('content_types')
    tail = [NOSNIFF] if types is not None else []
    json_type = [['content-type', 'application/json']] + tail
    if node.get('unreachable'):
        return 502, json_type, {'detail': 'Node unreachable'}
    status = node['status']
    if status in NODE_CREDENTIAL_STATUSES:
        return 502, json_type, NODE_TOKEN_REJECTED
    headers = [[n.lower(), v] for n, v in node['headers']
               if n.lower() in keep and not _forward_header_forbidden(n.lower())]
    headers = [h for h in headers if h[0] not in add] + [[n, v] for n, v in add.items()]
    if status >= 400 and policy.get('errors', 'map') == 'map':
        document = forward_inspect(node)
        if document is not None and any(status_listed(status, m['status']) and typed_match(m['body'], document)
                                         for m in policy.get('pass_typed', [])):
            rest = [h for h in headers if h[0] != 'content-type']
            return status, [['content-type', 'application/json']] + rest + tail, 'node'
        if isinstance(document, dict) and 'detail' in document:
            return status, json_type, {'detail': document['detail']}
        return 502, json_type, {'detail': f'Node returned HTTP {status}'}
    if types is None:
        return status, headers, 'node'
    rest = [h for h in headers if h[0] != 'content-type']
    if status in NO_CONTENT_STATUSES:
        return status, rest + tail, 'node'
    media_type = node_media_type(node['headers'])
    if media_type not in types:
        return 502, json_type, NODE_CONTENT_TYPE_REJECTED
    return status, [['content-type', media_type]] + rest + tail, 'node'


def browser_session_origin(method, headers, origin):
    """The CSRF check on a browser_session route: None to go on, or 403. A write
    method (not GET, HEAD, OPTIONS) needs Origin equal to the controller origin,
    or without Origin a Referer under it."""
    if method in SAFE_METHODS:
        return None
    values = {n.lower(): v for n, v in headers}
    if 'origin' in values:
        return None if values['origin'] == origin else 403
    referer = values.get('referer', '')
    return None if referer == origin or referer.startswith(origin + '/') else 403


def edge_method(docs, method, path, core=None):
    """(owner, route, forwarded method) for a request, with implicit HEAD.

    A HEAD request goes to a route that lists HEAD. Otherwise an http route that
    lists GET serves it: the edge forwards GET and drops the response body,
    keeping the status and headers. In precedence, a GET route counts as listing
    HEAD; among routes of the winning template the one that lists HEAD wins.
    WebSocket routes never serve HEAD.
    """
    if method != 'HEAD':
        found = resolve_route(docs, method, path, core)
        return None if found is None else (found[0], found[1], method)
    candidates = [('core', r) for r in (core or {}).get('reserved_routes', [])]
    candidates += [(d['manifest']['id'], r) for d in docs for r in d['manifest']['routes']]
    matched = [(o, r) for o, r in candidates if match(r['path'], path) is not None]
    able = [(o, r) for o, r in matched if 'HEAD' in methods_of(r)
            or ('GET' in methods_of(r) and r.get('kind', 'http') == 'http')]
    if not able:
        return ('method', None, None) if matched else None
    best = max(precedence(r['path']) for _, r in able)
    top = [row for row in able if precedence(row[1]['path']) == best]
    owner, route = next((row for row in top if 'HEAD' in methods_of(row[1])), top[0])
    return owner, route, 'HEAD' if 'HEAD' in methods_of(route) else 'GET'


def edge_preflight(docs, path, headers, cors, core=None):
    """The edge's answer to a CORS preflight (OPTIONS with Origin and
    Access-Control-Request-Method): (status, headers). It is never forwarded,
    even to a route that lists OPTIONS. cors is core-local policy
    {origins, credentials?, max_age?}. 404 when no route matches the path, 403
    without CORS headers for an origin or method the policy or routes do not
    allow, else 204 with the methods the matching routes serve (implicit HEAD
    included)."""
    values = {n.lower(): v for n, v in headers}
    origin, wanted = values.get('origin'), values.get('access-control-request-method')
    matched = [r for d in docs for r in d['manifest']['routes'] if match(r['path'], path) is not None]
    matched += [r for r in (core or {}).get('reserved_routes', []) if match(r['path'], path) is not None]
    if not matched:
        return 404, []
    methods = set()
    for r in matched:
        methods |= methods_of(r)
        if 'GET' in methods_of(r) and r.get('kind', 'http') == 'http':
            methods.add('HEAD')
    methods.discard('OPTIONS')
    if origin not in cors.get('origins', []) or wanted not in methods:
        return 403, []
    out = [['access-control-allow-origin', origin], ['vary', 'origin'],
           ['access-control-allow-methods', ', '.join(m for m in sorted(ALL_METHODS) if m in methods)],
           ['access-control-max-age', str(cors.get('max_age', 600))]]
    if values.get('access-control-request-headers'):
        out.append(['access-control-allow-headers', values['access-control-request-headers'].lower()])
    if cors.get('credentials'):
        out.append(['access-control-allow-credentials', 'true'])
    return 204, out


def edge_cors_headers(request_headers, response_headers, cors):
    """Response headers after the edge's CORS rule for an ordinary request: capability
    access-control-* headers are removed; for an allowed Origin the edge adds its own."""
    out = [[n, v] for n, v in response_headers if not n.startswith('access-control-')]
    origin = {n.lower(): v for n, v in request_headers}.get('origin')
    if origin in cors.get('origins', []):
        out += [['access-control-allow-origin', origin], ['vary', 'origin']]
        if cors.get('credentials'):
            out.append(['access-control-allow-credentials', 'true'])
    return out


ERROR_PROFILES = ('legacy', 'a4')


def edge_scope_allows(profile, granted, required):
    """The edge's scope rule. a4: the hierarchy. legacy (default until the public
    contract changes): admin implies every scope, otherwise exact membership. The
    legacy rule never allows more than the hierarchy, so the capability's recheck
    (always the hierarchy) never refuses what the edge let through."""
    if profile == 'a4':
        return satisfies(granted, required)
    return 'admin' in granted or required in granted


def edge_error(profile, status, scope=None):
    """Body of an error the edge answers itself, before dispatch or from a fault.
    a4: {"detail": "<fault or reason>"}. legacy: the legacy controller's bodies for
    401, 403 and the router's 404 and 405; other statuses as a4."""
    a4 = {400: 'invalid_request', 401: 'unauthenticated', 403: 'denied', 404: 'not_found', 405: 'method_not_allowed',
          409: 'conflict', 413: 'body_too_large', 429: 'resource_exhausted', 501: 'unsupported',
          502: 'backend_unavailable', 503: 'unavailable', 504: 'uncertain'}
    if profile == 'legacy':
        if status == 401:
            return {'error': 'Authentication required', 'auth_enabled': True}
        if status == 403 and scope is not None:
            return {'detail': {'code': 'insufficient_scope', 'message': f"Scope '{scope}' required"}}
        if status == 404:
            return {'detail': 'Not Found'}
        if status == 405:
            return {'detail': 'Method Not Allowed'}
    return {'detail': a4[status]}


def fault_result(fault, code=None, minor=None):
    """The result a sender writes for a fault: {"Err": fault}, with ABI 1.3 and a
    valid code {"Err": fault, "code": code}. A code that is not [a-z0-9_.]{1,64}
    is dropped, not sent: it may hold user text, so an SDK logs only that one was
    dropped and its length. Below 1.3 the code is never sent."""
    assert fault in FAULTS, fault
    if minor is None:
        minor = ABI['minor']
    if code is not None and minor >= 3 and isinstance(code, str) and FAULT_CODE.fullmatch(code):
        return {'Err': fault, 'code': code}
    return {'Err': fault}


def result_at(result, minor):
    """A result as it is sent on a connection at minor: the core relaying a
    provider's rpc result to its caller, or a receipt replayed to a retry. The
    code stays at 1.3 and is removed below it; the fault itself never changes."""
    if minor < 3 and 'code' in result:
        return {'Err': result['Err']}
    return dict(result)


def edge_fault(profile, result, scope=None):
    """(status, body) the edge answers for a fault result. The body is the
    profile's body for the status (edge_error); a fault code (ABI 1.3) is added
    as a top-level "code" member under either profile."""
    status = http_status(result['Err'])
    body = edge_error(profile, status, scope)
    if 'code' in result:
        body = dict(body, code=result['code'])
    return status, body


def wire_json(text):
    """A JSON value as the wire carries it: member order kept and integers exact,
    however large. Canonical JSON (receipt digests, manifest signing) is a separate,
    lossy form and never replaces the value. NaN and Infinity stay rejected."""
    value = strict_loads(text.encode('utf-8'))
    return _wire_text(value)


def receive_inbound(manifest, env, lifecycle, receipts, now_ms, scope=None):
    """Order of the capability end's answers to a core request.

    1. Inbound checks (not_found, invalid_request, unsupported, denied): answered,
       no receipt kept or looked up.
    2. Receipt lookup: replay (including conflict) or wait.
    3. Not serving: unavailable, and the receipt just begun is dropped.
    Returns ('answer', result), ('wait', None) or ('run', None).
    """
    try:
        check_inbound(manifest, env)
    except Fault as fault:
        return 'answer', {'Err': fault.fault}
    receipted = needs_receipt_for(env, manifest)
    if receipted:
        state, value = receipts.begin(env, now_ms, scope)
        if state == 'replay':
            return 'answer', value
        if state == 'wait':
            return 'wait', None
    try:
        lifecycle.admit(env['operation'])
    except Fault as fault:
        if receipted:
            receipts.cancel(env, now_ms, effect_started=False, scope=scope)
        return 'answer', {'Err': fault.fault}
    return 'run', None


# Revision 5 rules (B2.5 questions, CoreCall deadlines).

RPC_TIMEOUT_MS = 30000  # default timeout_ms of a call made outside a request


def call_timeout_ms(requested_ms=None, handling=None, now_ms=None, margin_ms=REPLY_MARGIN_MS):
    """timeout_ms an SDK sends on an rpc (to the core or through it). requested_ms
    is the caller's own bound (default RPC_TIMEOUT_MS). A call made while handling
    a request ({'received_at', 'timeout_ms'}) is also bounded by that request's
    remaining time less the reply margin. 'uncertain' would be pointless to wait
    for, so a call with no time left is refused with uncertain before it is sent."""
    bound = RPC_TIMEOUT_MS if requested_ms is None else requested_ms
    if handling is not None:
        remaining = handling['received_at'] + handling['timeout_ms'] - margin_ms - now_ms
        if remaining <= 0:
            raise Fault('uncertain', 'the request being handled has no time left for a call')
        bound = min(bound, remaining)
    return bound


def core_call_deadline_ms(payload, received_at_ms, on_behalf_of=None, now_ms=None):
    """The deadline the core applies to an rpc from a capability, to its own
    handler or to the forwarded call: the frame's timeout_ms, and with on_behalf_of
    no later than the named request's own deadline ({'dispatched_at', 'timeout_ms'})."""
    end = received_at_ms + payload['timeout_ms']
    if on_behalf_of is not None:
        end = min(end, on_behalf_of['dispatched_at'] + on_behalf_of['timeout_ms'])
    return end


def rpc_body_limit(received_bytes, limit):
    """A provider's limit on a streamed rpc request body (its own, not a manifest
    field). Past it the provider answers resource_exhausted at once, keeps no
    receipt (nothing ran), and acknowledges and drops the frames that still arrive
    until the caller's close. None while within the limit."""
    if limit is None or received_bytes <= limit:
        return None
    return {'Err': 'resource_exhausted'}


def answered_body_close(answer):
    """The close the sender of a request body sends once the request was answered
    before the body ended: 1009 when the answer is the body-limit 413, else 1000.
    The close changes nothing; the answer stands."""
    ok = answer.get('Ok') if isinstance(answer, dict) else None
    code = 1009 if isinstance(ok, dict) and ok.get('status') == 413 else 1000
    return {'chunk': 'close', 'close_code': code}


def check_stream_id(env, open_streams):
    """One stream ID space per connection (revision 5): an http or rpc request whose
    request ID names a stream open on the connection, in either direction, is
    answered conflict as an inbound check (no receipt), since any of them may open a
    stream under its ID. A sender picks IDs that are not open; only a race is refused."""
    if env['operation'] in ('http', 'rpc') and env['request_id'] in open_streams:
        raise Fault('conflict', f'{env["request_id"]} names an open stream on this connection')


def reconnect_delays(initial_ms=RECONNECT_INITIAL_MS, max_ms=RECONNECT_MAX_DELAY_MS,
                     give_up_ms=RECONNECT_GIVE_UP_MS):
    """Delays a worker waits before each reconnect attempt: doubling from initial_ms,
    at most max_ms each, until the next attempt would start give_up_ms after the loss."""
    delays, spent, delay = [], 0, initial_ms
    while spent + delay < give_up_ms:
        delays.append(delay)
        spent += delay
        delay = min(delay * 2, max_ms)
    return delays


def on_connection_loss(inflight, will_reconnect):
    """What a capability does with work in flight when its connection is lost.

    inflight maps request IDs to {'receipted': bool}. No reply is ever sent for
    them, on any connection. Unreceipted work is cancelled. Receipted work keeps
    running under the late-work cap when the worker will reconnect (ABI 1.1, a
    readmit or plain-hello plan); its result, or uncertain at the cap, goes only to
    its receipt. A worker that will not reconnect (ABI 1.0, refused, given up)
    exits and cancels it: a fence. A late return after any cancellation is discarded."""
    return {rid: ('continue' if will_reconnect and row['receipted'] else 'cancel')
            for rid, row in inflight.items()}


def application_parts(size, max_message_bytes):
    """A capability's own split of an application message larger than its route's
    max_message_bytes (at most 16 MiB): the number of WebSocket messages it sends,
    each within the cap. The contract carries no larger message; the application
    protocol numbers and joins the parts (for example a terminal scrollback)."""
    return -(-size // max_message_bytes)


class EffectSignal:
    """Whether a request's effect may have started, for the cancellation rules.

    Before its handler is invoked, no effect has started. Invoking the handler
    counts as started unless the handler declares no_effect_yet(); that
    declaration lasts until effect_starting(), after which it cannot be made
    again for the request.
    """

    def __init__(self):
        self.state = 'pending'

    def invoke(self):
        self.state = 'invoked'

    def no_effect_yet(self):
        if self.state == 'cancelled':
            raise ValueError('the request was cancelled')
        if self.state == 'effect':
            raise ValueError('an effect has already started')
        if self.state == 'pending':
            raise ValueError('the handler has not been invoked')
        self.state = 'held'

    def effect_starting(self):
        if self.state == 'pending':
            raise ValueError('the handler has not been invoked')
        if self.state == 'cancelled':
            raise ValueError('the request was cancelled')
        self.state = 'effect'

    def cancel(self):
        """The receiver cancelled the work (late-work cap, fence). started keeps the
        value it had; effect_starting and no_effect_yet are refused from now on."""
        self.was_started = self.started
        self.state = 'cancelled'

    @property
    def started(self):
        if self.state == 'cancelled':
            return self.was_started
        return self.state in ('invoked', 'effect')


def main(argv):
    if len(argv) >= 2 and argv[0] == 'verify':
        docs = [json.loads(Path(p).read_text()) for p in argv[1:]]
        for d in docs:
            verify_manifest(d)
        print('ok')
        return 0
    print('usage: controller_capability.py verify MANIFEST...', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
