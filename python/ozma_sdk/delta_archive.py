# SPDX-License-Identifier: MIT
"""Bounded, canonical offline archives for portable delta workflows."""

import hashlib
import hmac
import json

from .delta_recipe import validate

_MAX_BYTES = 512 * 1024
_STATUSES = frozenset(
    ('pending', 'running', 'succeeded', 'failed', 'compensating', 'compensated', 'compensation_failed')
)


def _canonical(value):
    try:
        return json.dumps(
            value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False
        ).encode('utf-8')
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError('archive must contain valid JSON values') from exc


def dump(worker):
    """Serialize recipe and complete status as canonical UTF-8 JSON bytes."""
    recipe = worker.recipe
    validate(recipe)
    state = worker.status()
    state = {**state, 'count': len(state['audit'])}
    state.pop('packed', None)
    data = _canonical({'version': 1, 'recipe': recipe, 'state': state})
    if len(data) > _MAX_BYTES:
        raise ValueError('archive exceeds size limit')
    return data


def load(data, expected_digest):
    """Verify the exact byte digest, then return a validated recipe and state."""
    if type(data) is not bytes or len(data) > _MAX_BYTES:
        raise ValueError('invalid or oversized archive')
    if (
        type(expected_digest) is not str
        or len(expected_digest) != 64
        or any(c not in '0123456789abcdef' for c in expected_digest)
    ):
        raise ValueError('invalid expected archive digest')
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), expected_digest):
        raise ValueError('archive digest mismatch')
    try:
        archive = json.loads(
            data.decode('utf-8'), parse_constant=lambda _: (_ for _ in ()).throw(ValueError())
        )
    except (UnicodeError, ValueError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('invalid archive JSON') from exc
    if (
        type(archive) is not dict
        or set(archive) != {'version', 'recipe', 'state'}
        or type(archive['version']) is not int
        or archive['version'] != 1
    ):
        raise ValueError('invalid archive shape or version')
    if _canonical(archive) != data:
        raise ValueError('noncanonical archive')
    recipe, state = archive['recipe'], archive['state']
    digest = validate(recipe)
    validate_history(recipe, state, digest)
    return recipe, state


def validate_history(recipe, state, digest):
    nodes = recipe['nodes']
    names = set(nodes)
    if type(state) is not dict or set(state) != {'digest', 'undo', 'nodes', 'audit', 'count'}:
        raise ValueError('invalid workflow state shape')
    if state['digest'] != digest or type(state['undo']) is not bool:
        raise ValueError('workflow state binding mismatch')
    statuses = state['nodes']
    if (
        type(statuses) is not dict
        or set(statuses) != names
        or any(type(s) is not str or s not in _STATUSES for s in statuses.values())
    ):
        raise ValueError('invalid workflow node statuses')
    audit, count = state['audit'], state['count']
    if type(count) is not int or count < 0 or type(audit) is not list or len(audit) != count:
        raise ValueError('invalid workflow audit count')
    replay = dict.fromkeys(names, 'pending')
    active = None
    undo = False
    for event in audit:
        if (
            type(event) is not dict
            or type(event.get('node')) is not str
            or type(event.get('owner')) is not str
            or not event['owner'].strip()
            or type(event.get('fence')) is not int
            or event['fence'] <= 0
            or not {'node', 'status'} <= set(event)
            or event['node'] not in names
            or type(event['status']) is not str
            or event['status'] not in _STATUSES
        ):
            raise ValueError('invalid workflow audit event')
        name, status = event['node'], event['status']
        if 'evidence' in event:
            if active is None or type(event['evidence']) is not str or not event['evidence'].strip():
                raise ValueError('invalid reconciliation evidence')
        elif type(event.get('leader')) is not int or event['leader'] <= 0:
            raise ValueError('invalid leader fence')
        if active is not None:
            outcomes = (
                ('succeeded', 'failed')
                if replay[active] == 'running'
                else ('compensated', 'compensation_failed')
            )
            if active != name or status not in outcomes:
                raise ValueError('invalid completion')
            active = None
        elif (
            status == 'running'
            and not undo
            and replay[name] == 'pending'
            and all(replay[p] == 'succeeded' for p in nodes[name]['parents'])
        ):
            active = name
        elif (
            status == 'compensating'
            and replay[name] in ('succeeded', 'compensation_failed')
            and all(
                replay[n] in ('compensated', 'failed', 'pending')
                for n, node in nodes.items()
                if name in node['parents']
            )
        ):
            active = name
            undo = True
        else:
            raise ValueError('invalid workflow audit order')
        replay[name] = status
    if replay != statuses or (undo and not state['undo']) or (active and state['undo'] != undo):
        raise ValueError('workflow state differs from history')
