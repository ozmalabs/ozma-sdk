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


KEY_TYPES = {'ssh-ed25519', 'ssh-rsa', 'ecdsa-sha2-nistp256', 'ecdsa-sha2-nistp384',
             'ecdsa-sha2-nistp521', 'sk-ssh-ed25519@openssh.com'}


def check_public_part(text):
    """Require an OpenSSH public-key blob whose encoded type matches its name.

    Spelling alone admits any base64, including an `openssh-key-v1` private
    key, in the key position.
    """
    if text.startswith('SHA256:'):
        return
    words = text.split(' ')
    for i, word in enumerate(words[:-1]):
        if word in KEY_TYPES:
            name, blob = word, words[i + 1]
            break
    else:
        raise ValueError('publicPart has no public key')
    try:
        data = base64.b64decode(blob, validate=True)
        (size,) = struct.unpack('>I', data[:4])
        encoded = data[4:4 + size].decode('ascii')
    except (binascii.Error, struct.error, UnicodeDecodeError):
        raise ValueError('publicPart is not an OpenSSH public key') from None
    if encoded != name:
        raise ValueError('publicPart key type does not match its encoding')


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
            check_public_part(item['publicPart'])
        for mode in item['release']:
            if RELEASE_OPERATION[mode] not in vault['operations']:
                raise ValueError(f'{item["id"]}: vault {vault["id"]} cannot {RELEASE_OPERATION[mode]}')
    return graph


def use_item(graph, request, admitted, unlocked):
    """Outcome of one item use. Never returns material.

    `request` names `item`, `mode`, `purpose` and optionally the pinned
    `revision`. `admitted` is the set of `(item, mode, purpose)` tuples for
    which a `vault.use` decision admitted this principal; `unlocked` is the
    set of vault ids currently unlocked. Checks run in this order: admission,
    lock, revision.
    """
    if (not isinstance(request.get('item'), str) or request.get('mode') not in RELEASE_OPERATION
            or not request.get('purpose')):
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
