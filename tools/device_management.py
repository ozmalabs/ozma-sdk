# SPDX-License-Identifier: MIT
"""Reference semantics for device-management intent: structure and targeting."""
import json
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).resolve().parents[1] / 'spec/schemas/core/device-management-v1.schema.json'


class NotEvaluable(ValueError):
    """A native rule has no supplied evaluator; targeting cannot be decided."""


def verify(doc):
    Draft202012Validator(json.loads(SCHEMA.read_text())).validate(doc)
    intents = {(i['id'], i['revision']) for i in doc['intents']}
    if len(intents) != len(doc['intents']):
        raise ValueError('duplicate intent revision')
    filters = {f['id'] for f in doc['filters']}
    if len(filters) != len(doc['filters']):
        raise ValueError('duplicate filter id')
    ids = [a['id'] for a in doc['assignments']]
    if len(ids) != len(set(ids)):
        raise ValueError('duplicate assignment id')
    for assignment in doc['assignments']:
        if (assignment['intent']['id'], assignment['intent']['revision']) not in intents:
            raise ValueError(f'assignment {assignment["id"]} names an unknown intent revision')
        if 'startAt' in assignment and 'deadlineAt' in assignment and assignment['deadlineAt'] < assignment['startAt']:
            raise ValueError(f'assignment {assignment["id"]} has an inverted window')
        for target in assignment['targets']:
            if 'filter' in target and target['filter']['id'] not in filters:
                raise ValueError(f'assignment {assignment["id"]} names an unknown filter')
    for action in doc.get('actions', []):
        if action['expiresAt'] <= action['requestedAt']:
            raise ValueError(f'action {action["id"]} expires before it is requested')


def _filter_passes(doc, target, device, evaluate):
    if 'filter' not in target:
        return True
    rule = next(f for f in doc['filters'] if f['id'] == target['filter']['id'])
    if evaluate is None:
        raise NotEvaluable(rule['id'])
    matched = evaluate(rule['rule'], device)
    return matched if target['filter']['mode'] == 'include' else not matched


def targeted(doc, assignment, device, user, groups, evaluate=None):
    """Whether `assignment` applies to `user` on `device`.

    `groups` maps a group ref (as a tuple) to its {'kind': 'user'|'device', 'members': set} after
    the caller has resolved transitive membership. A user-group exclusion removes only a user-group
    inclusion and a device-group exclusion only a device-group inclusion; exclusion wins within the
    same kind. A filter without a supplied evaluator raises NotEvaluable rather than guessing.
    """
    member = lambda target, kind: (lambda g: g['kind'] == kind and
                                   (device if kind == 'device' else user) in g['members'])(
        groups[(target['group']['mesh'], target['group']['id'])])
    included = set()
    for target in assignment['targets']:
        if target['mode'] != 'include':
            continue
        if target['subject'] == 'all-users' and user is not None:
            kinds = {'user'}
        elif target['subject'] == 'all-devices':
            kinds = {'device'}
        elif target['subject'] == 'group':
            kinds = {k for k in ('user', 'device') if member(target, k)}
        else:
            kinds = set()
        if kinds and _filter_passes(doc, target, device, evaluate):
            included |= kinds
    for target in assignment['targets']:
        if target['mode'] == 'exclude':
            included -= {k for k in ('user', 'device') if member(target, k)}
    return bool(included)
