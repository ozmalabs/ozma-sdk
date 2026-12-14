# SPDX-License-Identifier: MIT
"""Reference checks for controller capability manifests and the capability wire.

The schemas check shape. This module checks what they cannot: route ownership
across a manifest set, requires resolution and acyclicity, topic ownership,
signature set shape, signing bytes and crypto policy, frame bounds, request IDs, ABI negotiation,
receipt replay, generation fencing and the single fault-to-HTTP mapping.
It is a fixture oracle, not a capability host.
"""
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import struct
import sys

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_SCHEMA = ROOT / 'spec/schemas/core/controller-capability-v1.schema.json'
WIRE_SCHEMA = ROOT / 'spec/schemas/core/capability-wire-v1.schema.json'

PROTOCOL_VERSION = 1
MAX_FRAME_BYTES = 64 * 1024
INLINE_BODY_BYTES = 32 * 1024  # body_b64 maxLength in the wire schema
SIGNING_DOMAIN = b'ozma-controller-capability-v1'
# Signature lengths for the algorithm IDs the vectors use. The authoritative
# list is org.ozma.crypto-suite/1; a verifier passes its own table. The
# composite is assumed to concatenate its parts' signatures in ID order.
SUITES = {
    'ml-dsa-65': {'signature_bytes': 3309},
    'ml-dsa-87': {'signature_bytes': 4627},
    'ed25519': {'signature_bytes': 64},
    'ml-dsa-65+ed25519': {'signature_bytes': 3309 + 64},
}
DEFAULT_POLICY = {'allowed': ['ml-dsa-65'], 'rule': {'kind': 'any'}}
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
    if isinstance(value, int):
        return str(value)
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


def _canonical(value):
    if isinstance(value, dict):
        items = sorted(value.items(), key=lambda item: item[0].encode('utf-16-be'))
        return '{' + ','.join(json.dumps(k, ensure_ascii=False) + ':' + _canonical(v) for k, v in items) + '}'
    if isinstance(value, list):
        return '[' + ','.join(_canonical(v) for v in value) + ']'
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    return _number(value)


def canonical(value):
    return _canonical(value).encode('utf-8')


# Manifests.

def signing_message(doc, signature):
    """Bytes one signature covers: domain, algorithm ID, key ID, canonical manifest.

    The algorithm ID is inside the signed bytes, so a signature cannot be
    relabelled as another algorithm. Each signature covers only the manifest,
    not the other signatures.
    """
    algorithm = signature['algorithm'].encode('ascii')
    key_id = signature['key_id'].encode('ascii')
    return (SIGNING_DOMAIN + b'\0' + struct.pack('>I', len(algorithm)) + algorithm
            + struct.pack('>I', len(key_id)) + key_id + canonical(doc['manifest']))


def _primitive(algorithm):
    from cryptography.hazmat.primitives.asymmetric import ed25519, mldsa
    return {
        'ml-dsa-65': (mldsa.MLDSA65PrivateKey.from_seed_bytes, mldsa.MLDSA65PublicKey.from_public_bytes, 1952),
        'ml-dsa-87': (mldsa.MLDSA87PrivateKey.from_seed_bytes, mldsa.MLDSA87PublicKey.from_public_bytes, 2592),
        'ed25519': (ed25519.Ed25519PrivateKey.from_private_bytes, ed25519.Ed25519PublicKey.from_public_bytes, 32),
    }[algorithm]


def crypto_verify(doc, signature, public_key):
    """Verify one signature. Needs the optional `cryptography` package with ML-DSA.

    A composite verifies every part over the same message; its public key and
    signature are the parts concatenated in ID order.
    """
    from cryptography.exceptions import InvalidSignature
    message = signing_message(doc, signature)
    blob = bytes.fromhex(signature['signature'])
    parts = signature['algorithm'].split('+')
    for part in parts:
        _, load, key_bytes = _primitive(part)
        size = SUITES[part]['signature_bytes']
        key, public_key = public_key[:key_bytes], public_key[key_bytes:]
        sig, blob = blob[:size], blob[size:]
        try:
            load(key).verify(sig, message)
        except (InvalidSignature, ValueError):
            return False
    return not blob and not public_key


def sign(doc, algorithm, key_id, seeds):
    """Append a signature made from key seeds, one per composite part. Test tooling only."""
    signature = {'algorithm': algorithm, 'key_id': key_id, 'signature': ''}
    message = signing_message(doc, signature)
    signature['signature'] = b''.join(_primitive(part)[0](seed).sign(message)
                                      for part, seed in zip(algorithm.split('+'), seeds)).hex()
    doc['signatures'].append(signature)
    return doc


def public_key(algorithm, seeds):
    from cryptography.hazmat.primitives import serialization
    raw = serialization.Encoding.Raw, serialization.PublicFormat.Raw
    return b''.join(_primitive(part)[0](seed).public_key().public_bytes(*raw)
                    for part, seed in zip(algorithm.split('+'), seeds))


def check_signatures(doc, suites=SUITES):
    """Shape of the signature set: known algorithms, exact lengths, no repeats."""
    seen = set()
    for signature in doc['signatures']:
        suite = suites.get(signature['algorithm'])
        if suite is None:
            raise ValueError(f'unknown signature algorithm {signature["algorithm"]}')
        if len(signature['signature']) != 2 * suite['signature_bytes']:
            raise ValueError(f'{signature["algorithm"]} signature must be {suite["signature_bytes"]} bytes')
        key = (signature['algorithm'], signature['key_id'])
        if key in seen:
            raise ValueError(f'duplicate signature {key[0]} {key[1]}')
        seen.add(key)


def shape_verify(doc, signature, public_key):
    """Stand-in when no crypto library is present: trusts any well-formed signature."""
    return True


def admit(doc, trust, policy=DEFAULT_POLICY, verify=shape_verify, suites=SUITES):
    """Apply a verifier's crypto policy. Returns the accepted signatures.

    trust maps key_id to (algorithm, public key bytes). A signature counts only
    if its algorithm is allowed, its key is trusted for that algorithm and it
    verifies. Signatures that do not count are ignored, except that an unknown
    algorithm rejects the manifest. Rules:
      any                    at least one counting signature;
      threshold, count       counting signatures from at least count distinct keys;
      all-of, algorithms     a counting signature for every listed algorithm.
    """
    verify_manifest(doc, suites)
    counted = []
    for signature in doc['signatures']:
        trusted = trust.get(signature['key_id'])
        if signature['algorithm'] not in policy['allowed'] or trusted is None \
                or trusted[0] != signature['algorithm']:
            continue
        if verify(doc, signature, trusted[1]):
            counted.append(signature)
    rule = policy['rule']
    if rule['kind'] == 'any':
        ok = bool(counted)
    elif rule['kind'] == 'threshold':
        ok = len({s['key_id'] for s in counted}) >= rule['count']
    elif rule['kind'] == 'all-of':
        ok = set(rule['algorithms']) <= {s['algorithm'] for s in counted}
    else:
        raise ValueError(f'unknown policy rule {rule["kind"]}')
    if not ok:
        have = sorted({s['algorithm'] for s in counted}) or ['none']
        raise ValueError(f'signature policy {rule["kind"]} not met by {", ".join(have)}')
    return counted


def segments(prefix):
    return prefix.split('/')[1:]


def _param(segment):
    return segment.startswith('{')


def _segment_match(a, b):
    return a == b or _param(a) or _param(b)


def overlaps(p, q):
    """Whether one prefix can match a path the other also matches."""
    a, b = segments(p), segments(q)
    return all(_segment_match(x, y) for x, y in zip(a, b))


def matches(prefix, path):
    want, have = segments(prefix), path.split('?')[0].split('/')[1:]
    return len(have) >= len(want) and all(
        (_param(w) and h) or w == h for w, h in zip(want, have))


def verify_manifest(doc, suites=SUITES):
    _manifest_validator.validate(doc)
    m = doc['manifest']
    check_signatures(doc, suites)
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
        if route.get('scope') not in ('read', 'write', 'admin'):
            raise ValueError(f'{m["id"]}: route {route["id"]} has no scope')
        if route['kind'] == 'websocket' and route['methods'] != ['GET']:
            raise ValueError(f'{m["id"]}: websocket route {route["id"]} must be GET only')
        for other in m['routes'][i + 1:]:
            if len(segments(route['prefix'])) == len(segments(other['prefix'])) \
                    and overlaps(route['prefix'], other['prefix']) \
                    and set(route['methods']) & set(other['methods']):
                raise ValueError(f'{m["id"]}: routes {route["id"]} and {other["id"]} are ambiguous')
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


def verify_set(docs, core):
    """Check a set of manifests against one core. Returns a dependency-first load order."""
    manifests = [verify_manifest(d) for d in docs]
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
    owned = [('core', p) for p in core['reserved_prefixes']]
    for m in manifests:
        for route in m['routes']:
            for owner, prefix in owned:
                if owner != m['id'] and overlaps(prefix, route['prefix']):
                    what = 'reserved core prefix' if owner == 'core' else f'route of {owner}'
                    raise ValueError(f'{m["id"]}: route prefix {route["prefix"]} overlaps {what} {prefix}')
        owned += [(m['id'], r['prefix']) for r in m['routes']]
    publishers = {(t['topic'], t['major']): 'core' for t in core['topics']}
    for m in manifests:
        for t in m['events']['publish']:
            key = (t['topic'], t['major'])
            if key in publishers:
                raise ValueError(f'topic {t["topic"]}/{t["major"]} is published by both {publishers[key]} and {m["id"]}')
            publishers[key] = m['id']
    for m in manifests:
        for t in m['events']['subscribe']:
            if (t['topic'], t['major']) not in publishers:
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


def check_update(docs, new, core):
    """Admit a staged update only if the set with it replacing its predecessor verifies."""
    ids = [d['manifest']['id'] for d in docs]
    if new['manifest']['id'] not in ids:
        raise ValueError(f'{new["manifest"]["id"]} is not loaded')
    return verify_set([new if d['manifest']['id'] == new['manifest']['id'] else d for d in docs], core)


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


def resolve_route(docs, method, path):
    """(capability id, route) the core forwards to, or None for no route.

    The longest matching prefix that lists the method wins. A path whose
    prefix matches but whose method is not listed resolves to ('method', None).
    """
    best, seen = None, False
    for d in docs:
        for route in d['manifest']['routes']:
            if matches(route['prefix'], path):
                seen = True
                if method in route['methods'] and (
                        best is None or len(segments(route['prefix'])) > len(segments(best[1]['prefix']))):
                    best = (d['manifest']['id'], route)
    if best is None and seen:
        return ('method', None)
    return best


def authorize_http(docs, payload):
    """Recheck, as the core does before dispatch, that the context carries the route scope."""
    found = resolve_route(docs, payload['method'], payload['path'])
    if found is None or found[1] is None or found[1]['id'] != payload['route']:
        raise Fault('not_found', f'no route {payload["route"]} for {payload["method"]} {payload["path"]}')
    if found[1]['scope'] not in payload['context']['scopes']:
        raise Fault('denied', f'route {payload["route"]} needs scope {found[1]["scope"]}')
    return found


# Frames.

def encode_frame(envelope):
    body = json.dumps(envelope, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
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


def strict_loads(body):
    try:
        text = body.decode('utf-8')
        return json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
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


def envelope_kind(env):
    """Return 'request' or 'response', or raise Close for a frame that is not an envelope."""
    if not isinstance(env, dict) or set(env) not in (REQUEST_KEYS, RESPONSE_KEYS):
        raise Close('not a broker envelope')
    version, request_id = env['protocol_version'], env['request_id']
    if isinstance(version, bool) or not isinstance(version, int) or not isinstance(request_id, str):
        raise Close('envelope field types')
    kind = 'request' if 'operation' in env else 'response'
    if kind == 'request' and (env['operation'] not in OPERATIONS or not isinstance(env['payload'], dict)):
        raise Close('unknown operation')
    if kind == 'response' and not (isinstance(env['result'], dict) and len(env['result']) == 1
                                   and set(env['result']) <= {'Ok', 'Err'}):
        raise Close('result is not Ok or Err')
    return kind


def check_envelope(env):
    """Return 'request' or 'response'. Raise Close or Fault('invalid_request')."""
    kind = envelope_kind(env)
    version, request_id = env['protocol_version'], env['request_id']
    if version != PROTOCOL_VERSION:
        raise Fault('invalid_request', f'protocol_version {version}')
    if not valid_request_id(request_id):
        raise Fault('invalid_request', 'request_id must be 1..128 of [A-Za-z0-9._-]')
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


def check_result(operation, result, phase=None):
    """Validate an Ok value against the request it answers."""
    if 'Err' in result:
        return
    name = {'hello': 'helloResult', 'http': 'httpResult', 'stream': 'ack', 'event': 'ack'}.get(operation)
    if operation == 'lifecycle':
        name = 'healthResult' if phase == 'health' else 'ack'
    if name:
        _results[name].validate(result['Ok'])


class Connection:
    """Core side of one capability connection, enough to classify frames.

    handles maps launch handles to (capability, generation).
    """

    def __init__(self, core_abi, handles, receipt_ttl_ms=600000, stream_window=8):
        self.core_abi, self.handles = core_abi, handles
        self.receipt_ttl_ms, self.stream_window = receipt_ttl_ms, stream_window
        self.bound = None
        self.outstanding = {}  # request_id -> operation the core sent, lifecycle as lifecycle:<phase>
        self.streams = {}      # stream id -> next seq from the capability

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
            check_envelope(env)
            check_result(operation, env['result'], phase)
        except (Fault, ValidationError) as error:
            raise Fault('backend_unavailable', f'invalid response: {error}') from None
        return 'accept', env['result']

    def receive(self, data):
        """Classify one frame from the capability: ('accept', value) or ('discard', None).

        Raises Close, or Fault: for a request, the reply; for a response, the
        outcome of the request it answers.
        """
        env, rest = read_frame(data)
        if rest:
            raise Close('bytes after frame')
        if envelope_kind(env) == 'response':
            return self._response(env)
        check_envelope(env)
        if self.bound is None:
            if env['operation'] != 'hello':
                raise Close('first frame must be hello')
            binding = self.handles.get(env['payload']['launch_handle'])
            if binding is None:
                raise Fault('denied', 'unknown launch handle')
            contract = negotiate(self.core_abi, env['payload']['contract'])
            self.bound = binding
            return 'accept', {'contract': contract, 'capability': binding[0], 'generation': binding[1],
                              'max_frame_bytes': MAX_FRAME_BYTES, 'receipt_ttl_ms': self.receipt_ttl_ms,
                              'stream_window': self.stream_window}
        if env['operation'] == 'hello':
            raise Fault('invalid_request', 'hello after negotiation')
        check_request(env, 'capability')
        if env['operation'] == 'stream':
            stream = env['payload']['stream']
            if stream not in self.streams:
                raise Fault('not_found', f'no open stream {stream}')
            if env['payload']['seq'] != self.streams[stream]:
                raise Fault('invalid_request', f'stream {stream} expected seq {self.streams[stream]}')
            self.streams[stream] += 1
        return 'accept', env


def request_digest(env):
    """Identity of a request for retry. Key order and the remaining timeout do not count."""
    payload = {k: v for k, v in env['payload'].items() if k != 'timeout_ms'}
    return hashlib.sha256(canonical({'operation': env['operation'], 'payload': payload})).hexdigest()


class Receipts:
    """Receiver-side receipts: one execution per request_id within the TTL."""

    def __init__(self, ttl_ms):
        self.ttl_ms, self.rows = ttl_ms, {}

    def submit(self, env, now_ms, execute):
        """Return (result, executed)."""
        digest = request_digest(env)
        row = self.rows.get(env['request_id'])
        if row is not None and now_ms < row[2]:
            if row[0] != digest:
                return {'Err': 'conflict'}, False
            return row[1], False
        result = execute(env)
        self.rows[env['request_id']] = (digest, result, now_ms + self.ttl_ms)
        return result, True


def needs_receipt(env, docs):
    op = env['operation']
    if op == 'http':
        found = resolve_route(docs, env['payload']['method'], env['payload']['path'])
        return not found or found[1] is None or found[1]['scope'] != 'read'
    return op in ('rpc', 'event', 'lifecycle')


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
