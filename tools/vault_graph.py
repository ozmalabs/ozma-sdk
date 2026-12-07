# SPDX-License-Identifier: MIT
"""Reference semantics for the vault graph: structure checks and item use."""
import base64
import binascii
import json
import struct
import re
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).resolve().parents[1] / 'spec/schemas/core/vault-v1.schema.json'

# The vault operation each release mode needs.
RELEASE_OPERATION = {'sign-only': 'sign', 'secret': 'reveal', 'public': 'metadata'}
# Lint for obvious secret material. Passing it does not prove a record is free
# of secrets; the schema's bounded fields are the actual boundary.
SECRET_MARKERS = re.compile(
    r'-----begin|private[ _-]?key|begin[ _-]openssh|begin[ _-]pgp[ _-]private|age-secret-key-|'
    r'\b(ghp|gho|ghs|github_pat|xox[abprs]|sk_live|glpat)[-_][A-Za-z0-9_]{8,}|'
    r'\bAKIA[0-9A-Z]{16}\b|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.', re.I)


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


# Public-key wire layouts (RFC 4253 6.6, RFC 5656 3.1, RFC 8709 4, OpenSSH
# PROTOCOL.u2f). Each field is a length-prefixed string; `point` is an
# uncompressed EC point of the stated length.
EC_POINT = {'nistp256': 65, 'nistp384': 97, 'nistp521': 133}
KEY_LAYOUTS = {
    'ssh-ed25519': ('ed25519',),
    'ssh-rsa': ('mpint', 'mpint'),
    'ecdsa-sha2-nistp256': ('curve', 'point'),
    'ecdsa-sha2-nistp384': ('curve', 'point'),
    'ecdsa-sha2-nistp521': ('curve', 'point'),
    'sk-ssh-ed25519@openssh.com': ('ed25519', 'application'),
    'sk-ecdsa-sha2-nistp256@openssh.com': ('curve', 'point', 'application'),
}
KEY_LINE_KINDS = {'ssh-key', 'ssh-certificate-authority'}


def check_key_blob(name, blob):
    """Require a complete public-key blob of type `name` and nothing more.

    Every byte must belong to a public field of that key type, so no private
    key or other payload can ride along after a valid prefix.
    """
    try:
        data = base64.b64decode(blob, validate=True)
    except binascii.Error:
        raise ValueError('publicPart is not base64') from None
    fields, offset = [], 0
    while offset < len(data):
        if offset + 4 > len(data):
            raise ValueError('publicPart has a truncated field')
        (size,) = struct.unpack('>I', data[offset:offset + 4])
        offset += 4
        if offset + size > len(data):
            raise ValueError('publicPart has a truncated field')
        fields.append(data[offset:offset + size])
        offset += size
    layout = KEY_LAYOUTS[name]
    if len(fields) != 1 + len(layout) or fields[0] != name.encode():
        raise ValueError('publicPart key type does not match its encoding')
    curve = name.split('-')[-1].split('@')[0]
    for kind, value in zip(layout, fields[1:]):
        if kind == 'ed25519' and len(value) != 32:
            raise ValueError('publicPart ed25519 key must be 32 bytes')
        if kind == 'curve' and value != curve.encode():
            raise ValueError('publicPart curve does not match its key type')
        if kind == 'point' and (len(value) != EC_POINT[curve] or value[:1] != b'\x04'):
            raise ValueError('publicPart is not an uncompressed EC point')
        if kind == 'mpint' and (not value or value[0] & 0x80 or (value[0] == 0 and len(value) > 1
                                                                 and not value[1] & 0x80)):
            raise ValueError('publicPart RSA integer is not a positive minimal mpint')
        if kind == 'application' and not value.startswith(b'ssh:'):
            raise ValueError('publicPart security-key application must start with ssh:')
    if name == 'ssh-rsa' and modulus_bits(fields[2]) < 2048:
        raise ValueError('publicPart RSA modulus is shorter than 2048 bits')
    return fields


def modulus_bits(value):
    value = value.lstrip(b'\x00')
    return (len(value) - 1) * 8 + value[0].bit_length() if value else 0

def check_public_part(kind, text):
    """Check `publicPart` against the form its item kind allows."""
    if text.startswith('SHA256:'):
        return
    words = text.split(' ')
    if kind in KEY_LINE_KINDS:
        position = 0
    elif kind == 'host-trust':
        position = 2 if words[0] in ('@cert-authority', '@revoked') else 1
    else:
        raise ValueError(f'{kind} items may carry only a SHA256 fingerprint')
    if len(words) <= position + 1:
        raise ValueError('publicPart has no public key in the expected position')
    name = words[position]
    if name not in KEY_LAYOUTS:
        if name.startswith(('ssh-mldsa', 'mldsa')) or name.endswith('-cert-v01@openssh.com'):
            raise ValueError(f'publicPart key type {name} is not supported by this draft; '
                             'record a SHA256 fingerprint instead')
        raise ValueError('publicPart has no public key in the expected position')
    return check_key_blob(name, words[position + 1])


def verify(graph):
    Draft202012Validator(json.loads(SCHEMA.read_text())).validate(graph)
    for text in strings(graph):
        if SECRET_MARKERS.search(text):
            raise ValueError('secret material in a vault record')
    ids = {}
    for group in ('vaults', 'items'):
        for record in graph[group]:
            if record['id'] in ids:
                raise ValueError(f'duplicate id {record["id"]}')
            ids[record['id']] = group
    vaults = {v['id']: v for v in graph['vaults']}
    native = set()
    for item in graph['items']:
        vault = vaults.get(item['vault'])
        if vault is None:
            raise ValueError(f'{item["id"]} names no vault')
        if (item['vault'], item['nativeRef']) in native:
            raise ValueError(f'{item["id"]}: native item already described')
        native.add((item['vault'], item['nativeRef']))
        if 'publicPart' in item:
            check_public_part(item['kind'], item['publicPart'])
        for mode in item['release']:
            if RELEASE_OPERATION[mode] not in vault['operations']:
                raise ValueError(f'{item["id"]}: vault {vault["id"]} cannot {RELEASE_OPERATION[mode]}')
    return graph


# Advisories do not reject a graph. Sources: CNSA 1.0 / CNSSP 15 (ECDSA
# P-384 only, RSA >= 3072); NIST IR 8547 (112-bit classical signatures
# deprecated after 2030; all classical signatures disallowed after 2035).
BELOW_CNSA_1 = {'ssh-ed25519', 'sk-ssh-ed25519@openssh.com', 'ecdsa-sha2-nistp256',
                'sk-ecdsa-sha2-nistp256@openssh.com', 'ecdsa-sha2-nistp521'}


def key_of(item):
    text = item.get('publicPart', '')
    if not text or text.startswith('SHA256:'):
        return None
    words = text.split(' ')
    if item['kind'] == 'host-trust':
        words = words[2:] if words[0] in ('@cert-authority', '@revoked') else words[1:]
    return words[0], words[1]


def advisories(graph):
    """Warnings for keys in a verified graph. Never changes or rejects it."""
    found = []
    for item in verify(graph)['items']:
        if item['kind'] not in KEY_LINE_KINDS | {'host-trust'}:
            continue
        key = key_of(item)
        if key is None:
            found.append({'item': item['id'], 'code': 'algorithm-unknown'})
            continue
        name, blob = key
        found.append({'item': item['id'], 'code': 'quantum-vulnerable', 'algorithm': name})
        weak = name in BELOW_CNSA_1
        if name == 'ssh-rsa':
            # Parsed fields, so trailing bytes cannot inflate the modulus.
            weak = modulus_bits(check_key_blob(name, blob)[2]) < 3072
        if weak:
            found.append({'item': item['id'], 'code': 'below-cnsa-1', 'algorithm': name})
    return found


def use_item(graph, request, admitted, unlocked):
    """Outcome of one item use. Never returns material.

    `request` names `item`, `mode`, `purpose` and optionally the pinned
    `revision`. `admitted` is the set of `(item, mode, purpose)` tuples for
    which a `vault.use` decision admitted this principal; `unlocked` is the
    set of vault ids currently unlocked. Checks run in this order: admission,
    lock, revision.
    """
    purpose, revision = request.get('purpose'), request.get('revision', '')
    if (not isinstance(request.get('item'), str) or request.get('mode') not in RELEASE_OPERATION
            or not isinstance(purpose, str) or not purpose or not isinstance(revision, str)):
        raise ValueError('malformed vault use request')
    items = {i['id']: i for i in graph['items']}
    item = items.get(request['item'])
    # Unknown items, unadmitted tuples and modes the item does not allow are
    # indistinguishable to the caller.
    key = (request['item'], request['mode'], request['purpose'])
    if item is None or key not in admitted or request['mode'] not in item['release']:
        return {'status': 'denied'}
    vault = {v['id']: v for v in graph['vaults']}[item['vault']]
    if vault['custody']['unlock'] not in ('none', 'ephemeral') and vault['id'] not in unlocked:
        return {'status': 'locked', 'vault': vault['id']}
    if 'revision' in request and request['revision'] != item['revision']:
        return {'status': 'unavailable', 'reason': 'pinned revision is not current'}
    outcome = {'sign-only': 'signed-at-holder', 'secret': 'released-once', 'public': 'public-part'}
    return {'status': outcome[request['mode']], 'item': item['id'], 'revision': item['revision']}
