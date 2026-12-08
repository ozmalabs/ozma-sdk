# SPDX-License-Identifier: MIT
"""Fixture oracle for graph Control; no provider or policy engine is involved."""

import json
from pathlib import Path
import unittest


def reaches_bootstrap(node, authorities, roots, chain=frozenset()):
    if node in roots:
        return True
    if node in chain or node not in authorities:
        return False
    parents = authorities[node]
    return bool(parents) and all(
        reaches_bootstrap(parent, authorities, roots, chain | {node}) for parent in parents
    )


def amend(facts):
    revisions = facts['revisions'].copy()
    enabled = set(facts['enabled'])
    results = []
    for attempt in facts['attempts']:
        candidate = attempt['candidate']
        approval = attempt['approval']
        target = candidate['target']
        # The candidate is data, never part of its own authority check.
        if (approval['candidate'] != candidate
                or not reaches_bootstrap(approval['issuer'], facts['authorities'], facts['bootstrap'])):
            results.append('denied')
        elif candidate['base'] != revisions:
            results.append('stale')
        else:
            remaining = enabled - set(candidate['disable'])
            recoverable = any(set(path) <= remaining for path in facts['verified_admin_paths'])
            lockout = attempt.get('lockout_approval', {})
            if not recoverable and not (
                lockout.get('candidate') == candidate
                and lockout.get('issuer') in facts['lockout_authorities']
            ):
                results.append('would-lock-out')
                continue
            enabled = remaining
            revisions[target] += 1
            results.append('committed')
    return {'results': results, 'revisions': revisions, 'enabled': sorted(enabled)}


def routes(facts):
    result = {'admitted': [], 'statuses': {}, 'released': {}}
    grants = {tuple(grant) for grant in facts['grants']}
    until = facts['grant_until']
    for source in facts.get('joined_inputs', []):
        grants.intersection_update(tuple(grant) for grant in source['grants'])
        until = min(until, source['until'])
    for route in facts['routes']:
        name = route['id']
        status = route['native_outcome']
        if status == 'allow':
            status = 'denied'
            if route['revision'] != facts['revision'] or facts['now'] >= route['fresh_until']:
                status = 'stale'
            elif (set(route['duties']) <= set(route['qualified_duties'])
                    and route['until'] <= until
                    and facts['now'] < route['until']
                    and all(tuple(effect) in grants for effect in route['effects'])):
                status = 'admitted'
                result['admitted'].append(name)
                result['released'][name] = route['effects']
        result['statuses'][name] = status
    return result


def restore(facts):
    return {
        'usable': facts['now'] < facts['current_use_until'] and facts['restore_granted'],
        'disposal': facts['disposal_evidence'],
    }


def place(facts):
    if facts['delete_on_close'] and facts['hold_requires_recoverability']:
        return 'blocked-by-hold'
    return 'admitted'


def disposal(facts):
    outstanding = {path: status for path, status in facts['paths'].items() if status != 'verified-erased'}
    return {
        'complete': facts['method_permitted'] and facts['inventory_complete'] and not outstanding,
        'ciphertext_remains': facts['ciphertext_remains'],
        'outstanding': outstanding,
    }


def share(facts):
    grant = facts['grant']
    last_release = None
    releases = []
    for request in facts['requests']:
        now = request['at']
        if (now >= grant['until'] or request['recipient'] != grant['recipient']
                or (last_release is not None and now - last_release < grant['interval'])):
            continue
        selected = request['evidence'].get(grant['view'])
        if selected and selected['at'] <= now < selected['fresh_until']:
            releases.append({'at': now, 'view': grant['view'], 'value': selected['value']})
            last_release = now
    return releases


def evaluate(operation, facts):
    return {
        'amend': amend, 'routes': routes, 'restore': restore,
        'place': place, 'disposal': disposal, 'share': share,
    }[operation](facts)


class ControlDraft(unittest.TestCase):
    def test_vectors(self):
        golden = Path(__file__).resolve().parents[2] / 'golden'
        vectors = json.loads((golden / 'control-draft.json').read_text())
        for case in vectors['cases']:
            with self.subTest(case=case['id']):
                self.assertEqual(evaluate(case['operation'], case['input']), case['expected'])
