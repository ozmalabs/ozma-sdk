# SPDX-License-Identifier: MIT
"""Reference checks for controller capability manifests and the capability wire.

The schemas check shape. This module checks what they cannot: route templates,
precedence and conflicts across a manifest set and the core's routes, the
policy for unauthenticated routes, the scope hierarchy, wildcard subscriptions,
per-method requirements, requires resolution and acyclicity, topic ownership,
signature set shape, signing bytes and crypto policy, frame bounds, request IDs, ABI negotiation,
lifecycle order, receipts and their scope, deadlines, stream windows and acknowledgements,
WebSocket and body limits, on_behalf_of, rpc routing, launch-handle revocation, generation
fencing and the single fault-to-HTTP mapping.
It is a fixture oracle, not a capability host.
"""
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import struct
import sys

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_SCHEMA = ROOT / 'spec/schemas/core/controller-capability-v1.schema.json'
WIRE_SCHEMA = ROOT / 'spec/schemas/core/capability-wire-v1.schema.json'

PROTOCOL_VERSION = 1
# Draft 1 defines contract ABI 1.0. Vectors use a core at 1.1 only to exercise negotiation.
DRAFT_ABI = {'major': 1, 'minor': 0}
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


def match(path, raw_path):
    """Parameters of raw_path under the template path, or None. Raw segments are not decoded."""
    have = raw_path.split('?')[0].split('/')[1:]
    params = {}
    for i, (kind, value) in enumerate(template(path)):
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
    return params if len(have) == len(template(path)) else None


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
    return _overlap(template(p), template(q))


def methods_of(route):
    return set(route.get('methods') or ALL_METHODS)


def route_conflict(a, b):
    """Two routes conflict when precedence cannot separate them: same shape and a common method."""
    return shape(a['path']) == shape(b['path']) and bool(methods_of(a) & methods_of(b))


def core_conflict(core_route, route):
    """A capability route against a core route. A core tail reserves its whole subtree for
    its methods, so a more specific capability template inside it still conflicts."""
    if not methods_of(core_route) & methods_of(route):
        return False
    if template(core_route['path'])[-1][0] == 'tail':
        return overlaps(core_route['path'], route['path'])
    return shape(core_route['path']) == shape(route['path'])


def satisfies(scopes, required):
    """admin includes write, which includes read. scopes is the granted set the core sent."""
    return any(SCOPE_RANK.get(s, 0) >= SCOPE_RANK[required] for s in scopes)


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


def resolve_route(docs, method, path, core=None):
    """(owner, route) the edge dispatches to, or None for no route.

    Among the templates that match the raw path and list the method, the one
    with the highest precedence wins: comparing segment by segment, a static
    segment beats a parameter, which beats a tail. A path that some template
    matches but none for this method resolves to ('method', None). With core,
    the core's reserved routes take part and resolve to ('core', route).
    """
    candidates = [('core', r) for r in (core or {}).get('reserved_routes', [])]
    candidates += [(d['manifest']['id'], r) for d in docs for r in d['manifest']['routes']]
    matched = [(owner, r) for owner, r in candidates if match(r['path'], path) is not None]
    listed = [(owner, r) for owner, r in matched if method in methods_of(r)]
    if listed:
        return max(listed, key=lambda row: precedence(row[1]['path']))
    return ('method', None) if matched else None


def check_context(route, context):
    """The core's context against the route's auth. An auth none route gets no
    principal; any other route needs a principal granted the route's scope or a
    higher one."""
    if route.get('auth') == 'none':
        if 'principal' in context or 'scopes' in context:
            raise Fault('invalid_request', f'route {route["id"]} is unauthenticated but the context has a principal')
        return
    if 'principal' not in context:
        raise Fault('denied', f'route {route["id"]} needs an authenticated principal')
    if not satisfies(context['scopes'], route['scope']):
        raise Fault('denied', f'route {route["id"]} needs scope {route["scope"]}')


def authorize_http(docs, payload, core=None):
    """Recheck, as the core does before dispatch, the route and the context's authority."""
    found = resolve_route(docs, payload['method'], payload['path'], core)
    if found is None or found[1] is None or found[1].get('id') != payload['route']:
        raise Fault('not_found', f'no route {payload["route"]} for {payload["method"]} {payload["path"]}')
    check_context(found[1], payload['context'])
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
    """Return 'request' or 'response'. Raise Close, Discard or Fault('invalid_request').

    A request with an invalid request_id is discarded: a reply would have to
    echo the ID, and a response with an invalid ID is not a valid frame.
    """
    kind = envelope_kind(env)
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


def check_result(operation, result, phase=None):
    """Validate an Ok value against the request it answers.

    phase is the lifecycle phase, or for http the route kind ('http' or 'websocket').
    """
    if 'Err' in result:
        return
    name = {'hello': 'helloResult', 'http': 'httpResult', 'stream': 'ack', 'event': 'ack'}.get(operation)
    if operation == 'lifecycle':
        name = 'healthResult' if phase == 'health' else 'ack'
    if name:
        _results[name].validate(result['Ok'])
    if operation == 'http' and result['Ok']['status'] == 101 and phase != 'websocket':
        raise Fault('backend_unavailable', 'status 101 answers only a websocket route')


def check_inbound(manifest, env):
    """What the capability end checks on a core request before it runs it.

    http: the route must be the capability's, list the method and match the
    path, and the context must fit the route's auth and scope. rpc: the
    contract must be provided. event: the topic must match a subscription,
    exactly or through a trailing wildcard.
    """
    p = env['payload']
    if env['operation'] == 'http':
        route = next((r for r in manifest['routes'] if r['id'] == p['route']), None)
        if route is None:
            raise Fault('not_found', f'no route {p["route"]}')
        if p['method'] not in route['methods']:
            raise Fault('invalid_request', f'route {route["id"]} does not list {p["method"]}')
        if match(route['path'], p['path']) is None:
            raise Fault('not_found', f'{p["path"]} does not match route {route["id"]}')
        check_context(route, p['context'])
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


def websocket_message(size):
    """A WebSocket message of size bytes is sent as one chunk, or closes the socket with 1009."""
    if size <= INLINE_BODY_BYTES:
        return 'send'
    return {'chunk': 'close', 'close_code': 1009}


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


def check_on_behalf_of(inflight, request_id, generation):
    """The core's check of rpc.on_behalf_of. Returns the authority to copy.

    inflight maps request IDs the core has in flight to the caller to
    {operation, generation, principal?, scopes?, session?}. Allowed for an
    http or rpc request that carries a principal (an http request on an
    auth none route has none), in flight on the caller's generation.
    """
    row = inflight.get(request_id)
    if row is None or row['generation'] != generation:
        raise Fault('denied', f'{request_id} is not in flight on generation {generation}')
    if row['operation'] in ('http', 'rpc') and 'principal' not in row:
        raise Fault('denied', f'{request_id} carries no principal')
    if row['operation'] not in ('http', 'rpc'):
        raise Fault('denied', f'{row["operation"]} carries no principal')
    return {k: row[k] for k in ('principal', 'scopes', 'session') if k in row}


def route_rpc(caller, payload, providers):
    """Provider the core forwards a capability's rpc to.

    providers maps 'contract/major' to {capability, state}. The caller must
    require the contract, and the method if its requirement lists methods; a
    provider that is not serving is unavailable.
    """
    key = (payload['contract'], payload['major'])
    check_call(caller, payload)
    provider = providers.get(f'{key[0]}/{key[1]}')
    if provider is None or provider['state'] != 'serving':
        raise Fault('unavailable', f'no serving provider of {key[0]}/{key[1]}')
    return provider['capability']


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

    handles maps launch handles to (capability, generation).
    """

    def __init__(self, core_abi, handles, receipt_ttl_ms=600000, stream_window=8, manifest=None):
        self.core_abi, self.handles = core_abi, handles
        self.receipt_ttl_ms, self.stream_window = receipt_ttl_ms, stream_window
        self.manifest = manifest  # the bound capability's manifest, when known
        self.bound = None
        self.closed = False
        # request_id -> operation the core sent: lifecycle:<phase>, http:<route kind>
        self.outstanding = {}
        self.streams = {}      # stream id -> next seq from the capability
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
        if self.closed:
            raise Close('connection revoked')
        env, rest = read_frame(data)
        if rest:
            raise Close('bytes after frame')
        if envelope_kind(env) == 'response':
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
        p = env['payload']
        if self.manifest is not None and env['operation'] == 'rpc':
            check_call(self.manifest, p)
        if self.manifest is not None and env['operation'] == 'event' and not any(
                (t['topic'], t['major']) == (p['topic'], p['major']) for t in self.manifest['events']['publish']):
            raise Fault('denied', f'{p["topic"]}/{p["major"]} is not in events.publish')
        if env['operation'] == 'stream':
            stream = p['stream']
            if stream not in self.streams:
                raise Fault('not_found', f'no open stream {stream}')
            if p['seq'] != self.streams[stream]:
                raise Fault('invalid_request', f'stream {stream} expected seq {self.streams[stream]}')
            # A close chunk may exceed the window by one, so a stalled stream can still be ended.
            if p['chunk'] != 'close' and self.unacked.get(stream, 0) >= self.stream_window:
                raise Fault('resource_exhausted', f'stream {stream} has {self.stream_window} unacknowledged frames')
            self.streams[stream] += 1
            self.unacked[stream] = self.unacked.get(stream, 0) + 1
            if p['chunk'] == 'close':
                del self.streams[stream]
        return 'accept', env


class Host:
    """The core's launch handles and connections for capability generations."""

    def __init__(self, core_abi, handles, **options):
        self.core_abi, self.handles, self.options = core_abi, dict(handles), options
        self.connections = []

    def connect(self):
        connection = Connection(self.core_abi, self.handles, **self.options)
        self.connections.append(connection)
        return connection

    def issue(self, handle, capability, generation):
        self.handles[handle] = (capability, generation)

    def unregister(self, capability, generation):
        """Revoke the generation's launch handles and close its connections."""
        for handle in [h for h, b in self.handles.items() if tuple(b) == (capability, generation)]:
            del self.handles[handle]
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


def request_digest(env):
    """Identity of a request for retry. Key order and the remaining timeout do not count."""
    payload = {k: v for k, v in env['payload'].items() if k != 'timeout_ms'}
    return hashlib.sha256(canonical({'operation': env['operation'], 'payload': payload})).hexdigest()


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
    """

    def __init__(self, ttl_ms):
        self.ttl_ms, self.rows = ttl_ms, {}

    def _expire(self, now_ms):
        for key in [k for k, row in self.rows.items() if row[2] is not None and now_ms >= row[2]]:
            del self.rows[key]

    def begin(self, env, now_ms, scope=None):
        """('run', None), ('wait', None) while the first execution runs, or ('replay', result)."""
        self._expire(now_ms)
        key, digest = (scope, env['request_id']), request_digest(env)
        row = self.rows.get(key)
        if row is None:
            self.rows[key] = [digest, _PENDING, None]
            return 'run', None
        if row[0] != digest:
            return 'replay', {'Err': 'conflict'}
        if row[1] is _PENDING:
            return 'wait', None
        return 'replay', replayable(row[1])

    def commit(self, env, result, now_ms, scope=None):
        self.rows[(scope, env['request_id'])] = [request_digest(env), result, now_ms + self.ttl_ms]

    def cancel(self, env, now_ms, effect_started, scope=None):
        if effect_started:
            self.commit(env, {'Err': 'uncertain'}, now_ms, scope)
        else:
            self.rows.pop((scope, env['request_id']), None)

    def submit(self, env, now_ms, execute, scope=None):
        """Run to completion: return (result, executed)."""
        state, value = self.begin(env, now_ms, scope)
        if state != 'run':
            return value, False
        result = execute(env)
        self.commit(env, result, now_ms, scope)
        return result, True


def needs_receipt(env, docs):
    """rpc, event, lifecycle and write- or admin-class http (an auth none route
    has the class of its methods). A WebSocket upgrade never keeps a receipt."""
    op = env['operation']
    if op == 'http':
        found = resolve_route(docs, env['payload']['method'], env['payload']['path'])
        if found and found[1] is not None and found[1]['kind'] == 'websocket':
            return False
        return not found or found[1] is None or route_class(found[1]) != 'read'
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
