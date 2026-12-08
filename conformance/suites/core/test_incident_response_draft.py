# SPDX-License-Identifier: MIT
"""Direct-owner fixture oracle; persistence and delivery providers are synthetic."""

from itertools import combinations
import json
from pathlib import Path
import unittest


def coverage(policy, reports, now):
    fresh = {
        source: report for source, report in reports.items()
        if 0 <= now - report['at'] < policy['fresh_for'] and report['result'] != 'observer-unavailable'
    }
    failures = [set(policy['observers'][source]['dependencies'])
                for source, report in fresh.items() if report['result'] == 'unreachable']
    return {
        'missing': sorted(set(policy['observers']) - fresh.keys()),
        'reachable': sorted(source for source, report in fresh.items() if report['result'] == 'reachable'),
        'independent_failure_pair': any(left.isdisjoint(right) for left, right in combinations(failures, 2)),
        'assessment': 'reachability-only' if fresh else 'unknown',
    }


def replay(policy, steps):
    state = {'incidents': [], 'seen': [], 'outbox': {}, 'reports': {}}
    outcomes = []
    active = None
    for step in steps:
        action = step['action']
        if action == 'restart':
            state = json.loads(json.dumps(state))
            active = next((row for row in reversed(state['incidents']) if row['status'] != 'resolved'), None)
            outcomes.append('restarted')
        elif action == 'observe':
            source = step['source']
            key = [source, step['signal']]
            if source not in policy['observers'] or step['subject'] != policy['subject']:
                outcomes.append('out-of-scope')
                continue
            if key in state['seen']:
                outcomes.append('duplicate')
                continue
            state['seen'].append(key)
            previous = state['reports'].get(source)
            if previous and step['at'] <= previous['at']:
                outcomes.append('late')
                continue
            report = {field: step[field] for field in ('source', 'subject', 'signal', 'result', 'at')}
            report.update(policy['observers'][source])
            state['reports'][source] = report
            if active is None and step['result'] == 'unreachable':
                incident_id = len(state['incidents']) + 1
                previous_incident = state['incidents'][-1] if state['incidents'] else None
                if previous_incident and (policy['recurrence'] != 'new-incident'
                                          or step['at'] <= previous_incident['timeline'][-1]['at']):
                    outcomes.append('recorded')
                    continue
                active = {'id': incident_id, 'owner': policy['owner'], 'status': 'triggered', 'timeline': []}
                if previous_incident:
                    active['recurrence_of'] = previous_incident['id']
                state['incidents'].append(active)
                state['outbox'][str(incident_id)] = {
                    'recipient': policy['owner'], 'notice': 'observer-reports-unreachable', 'attempts': [],
                }
            if active:
                active['timeline'].append({
                    'observation': report, 'coverage': coverage(policy, state['reports'], step['at']),
                })
            outcomes.append('recorded')
        elif action == 'check-coverage':
            assessment = coverage(policy, state['reports'], step['at'])
            if active:
                active['timeline'].append({'at': step['at'], 'coverage': assessment})
            outcomes.append(assessment)
        elif action == 'deliver':
            delivery = state['outbox'][str(step['incident'])]
            if 'delivered' in delivery['attempts']:
                outcomes.append('already-delivered')
                continue
            if active is None or active['id'] != step['incident'] or active['status'] != 'triggered':
                outcomes.append('no-longer-paging')
                continue
            delivery['attempts'].append(step['result'])
            outcomes.append(step['result'])
        elif action == 'dismiss':
            outcomes.append('dismissed')
        elif action in {'acknowledge', 'resolve'}:
            if active is None or active['id'] != step['incident'] or active['owner'] != step['actor']:
                outcomes.append('denied')
                continue
            target = 'acknowledged' if action == 'acknowledge' else 'resolved'
            if active['status'] == target:
                outcomes.append('unchanged')
                continue
            active['status'] = target
            active['timeline'].append({'status': target, 'actor': step['actor'], 'at': step['at'], 'reason': step['reason']})
            if target == 'resolved':
                active = None
            outcomes.append(target)
        else:
            raise ValueError(f'unknown action: {action}')
    return {'outcomes': outcomes, 'incidents': state['incidents'], 'outbox': state['outbox']}


class IncidentResponseDraft(unittest.TestCase):
    def test_vectors(self):
        golden = Path(__file__).resolve().parents[2] / 'golden'
        vectors = json.loads((golden / 'incident-direct-owner-draft.json').read_text())
        for case in vectors['cases']:
            with self.subTest(case=case['id']):
                self.assertEqual(replay(vectors['policy'], case['steps']), case['expected'])
