# SPDX-License-Identifier: MIT
"""Reference semantics for device-management intent: structure and targeting."""
import json
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).resolve().parents[1] / 'spec/schemas/core/device-management-v1.schema.json'


class NotEvaluable(ValueError):
    """The outcome depends on a native rule with no supplied evaluator."""


def verify(doc):
    Draft202012Validator(json.loads(SCHEMA.read_text())).validate(doc)
    intents = {(i['id'], i['revision']): i for i in doc['intents']}
    if len(intents) != len(doc['intents']):
        raise ValueError('duplicate intent revision')
    filters = {f['id']: f for f in doc['filters']}
    if len(filters) != len(doc['filters']):
        raise ValueError('duplicate filter id')
    assignments = {a['id']: a for a in doc['assignments']}
    if len(assignments) != len(doc['assignments']):
        raise ValueError('duplicate assignment id')
    for assignment in doc['assignments']:
        intent = intents.get((assignment['intent']['id'], assignment['intent']['revision']))
        if intent is None:
            raise ValueError(f'assignment {assignment["id"]} names an unknown intent revision')
        if (intent['kind'] == 'app') != ('install' in assignment):
            raise ValueError(f'assignment {assignment["id"]}: install intent is required for app intents only')
        if 'appSettings' in assignment and intent['kind'] != 'app':
            raise ValueError(f'assignment {assignment["id"]}: app settings are only allowed for app intents')
        if intent['kind'] == 'app-protection' and any(t['subject'] == 'all-devices' for t in assignment['targets']):
            # Intune targets app protection at users; device groups need the directory to detect.
            raise ValueError(f'assignment {assignment["id"]}: app protection targets users, not devices')
        if 'startAt' in assignment and 'deadlineAt' in assignment and assignment['deadlineAt'] < assignment['startAt']:
            raise ValueError(f'assignment {assignment["id"]} has an inverted window')
        for target in assignment['targets']:
            if 'filter' not in target:
                continue
            rule = filters.get(target['filter']['id'])
            if rule is None:
                raise ValueError(f'assignment {assignment["id"]} names an unknown filter')
            if rule['platform'] not in intent['platforms']:
                raise ValueError(f'assignment {assignment["id"]}: filter platform does not match the intent')
    for action in doc.get('actions', []):
        if action['expiresAt'] <= action['requestedAt']:
            raise ValueError(f'action {action["id"]} expires before it is requested')
    for row in doc['status']:
        if (row['intent']['id'], row['intent']['revision']) not in intents:
            raise ValueError('status names an unknown intent revision')
        if 'assignment' in row and assignments.get(row['assignment'], {}).get('intent') != row['intent']:
            raise ValueError('status names an assignment of a different intent')


def targeted(doc, assignment, device, user, groups, evaluate=None):
    """Whether `assignment` applies to `user` on `device`.

    `groups` maps a group ref (as a tuple) to {'kind': 'user'|'device', 'members': set}, with
    transitive membership already resolved. Exclusion wins within the same group kind and never
    crosses kinds. Exclusions are applied before any filter is evaluated. NotEvaluable is raised
    only when the answer depends on a filter that has no supplied evaluator.
    """
    def kinds_of(target):
        if target['subject'] == 'all-users':
            return {'user'} if user is not None else set()
        if target['subject'] == 'all-devices':
            return {'device'}
        g = groups[(target['group']['mesh'], target['group']['id'])]
        return {g['kind']} if (device if g['kind'] == 'device' else user) in g['members'] else set()

    excluded = set()
    for target in assignment['targets']:
        if target['mode'] == 'exclude':
            excluded |= kinds_of(target)
    rules = {f['id']: f['rule'] for f in doc['filters']}
    unknown = False
    for target in assignment['targets']:
        if target['mode'] != 'include' or not kinds_of(target) - excluded:
            continue
        if 'filter' not in target:
            return True
        if evaluate is None:
            unknown = True
            continue
        matched = evaluate(rules[target['filter']['id']], device)
        if matched == (target['filter']['mode'] == 'include'):
            return True
    if unknown:
        raise NotEvaluable('targeting depends on an unevaluated filter')
    return False
