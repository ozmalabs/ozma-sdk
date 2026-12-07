# SPDX-License-Identifier: MIT
"""Reference semantics for the vault graph: structure checks and item use."""
import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).resolve().parents[1] / 'spec/schemas/core/vault-v1.schema.json'

# The vault operation each release mode needs.
RELEASE_OPERATION = {'sign-only': 'sign', 'secret': 'reveal', 'public': 'metadata'}
# Kinds whose release modes are fixed by what the material is.
KIND_RELEASE = {'password': {'secret'}, 'host-trust': {'public'}, 'note': {'secret'}}
SECRET_MARKERS = re.compile(r'PRIVATE KEY|BEGIN OPENSSH|BEGIN PGP PRIVATE|^AGE-SECRET-KEY-', re.M)


def verify(graph):
    Draft202012Validator(json.loads(SCHEMA.read_text())).validate(graph)
    ids = {}
    for group in ('vaults', 'items'):
        for record in graph[group]:
            if record['id'] in ids:
                raise ValueError(f'duplicate id {record["id"]}')
            ids[record['id']] = group
    vaults = {v['id']: v for v in graph['vaults']}
    for vault in vaults.values():
        if vault['custody']['unlock'] == 'none' and vault['custody']['holder'] != 'device':
            raise ValueError(f'{vault["id"]}: only device-held vaults may be always unlocked')
    for item in graph['items']:
        vault = vaults.get(item['vault'])
        if vault is None:
            raise ValueError(f'{item["id"]} names no vault')
        allowed = KIND_RELEASE.get(item['kind'])
        if allowed is not None and not set(item['release']) <= allowed:
            raise ValueError(f'{item["id"]}: {item["kind"]} cannot be released as {item["release"]}')
        for mode in item['release']:
            if RELEASE_OPERATION[mode] not in vault['operations']:
                raise ValueError(f'{item["id"]}: vault {vault["id"]} cannot {RELEASE_OPERATION[mode]}')
        for value in [item.get('publicPart', '')] + list(item.get('labels', {}).values()):
            if SECRET_MARKERS.search(value):
                raise ValueError(f'{item["id"]}: secret material in a vault record')
    return graph


def use_item(graph, request, admitted, unlocked):
    """Outcome of one item use. Never returns material.

    `request` names `item`, `mode` (a release mode) and optionally the pinned
    `revision`. `admitted` is the set of item ids for which a `vault.use`
    scoped-access decision admitted this principal, purpose and mode;
    `unlocked` is the set of vault ids currently unlocked.
    """
    items = {i['id']: i for i in graph['items']}
    item = items.get(request['item'])
    # Unknown and unadmitted items are indistinguishable to the caller.
    if item is None or request['item'] not in admitted:
        return {'status': 'denied'}
    vault = {v['id']: v for v in graph['vaults']}[item['vault']]
    if request['mode'] not in item['release']:
        return {'status': 'refused', 'reason': 'release mode not permitted for item'}
    if 'revision' in request and request['revision'] != item['revision']:
        return {'status': 'unavailable', 'reason': 'pinned revision is not current'}
    if vault['custody']['unlock'] != 'none' and vault['id'] not in unlocked:
        return {'status': 'locked', 'vault': vault['id']}
    outcome = {'sign-only': 'signed-at-holder', 'secret': 'released-once', 'public': 'public-part'}
    return {'status': outcome[request['mode']], 'item': item['id'], 'revision': item['revision']}
