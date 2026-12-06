# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import unittest
import sys

SDK = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SDK / 'tools'))
from contract_ir import evaluate_decision


class VacuumGrain(unittest.TestCase):
    def test_room_assessment_after_chair_moves(self):
        path = Path(__file__).resolve().parents[2] / 'golden/vacuum-grain-draft.json'
        fixture = json.loads(path.read_text())
        intent = fixture['intent']
        navigation = fixture['initial_navigation']
        self.assertEqual(navigation['source'], 'household-world-ir')
        self.assertFalse(navigation['vacuum_has_scanned_house'])
        update = fixture['navigation_update']
        self.assertEqual(update['room'], intent['room'])
        self.assertFalse(update['old_route_available'])
        decision = json.loads((SDK / 'conformance/golden/cleaning-status-contract.json').read_text())['operations']['coverage']['decision']
        for case in fixture['cases']:
            with self.subTest(case=case['name']):
                requested = set(case.get('requested', intent['requested']))
                cleaned, blocked = set(), set()
                for report in case['reports']:
                    if report['pass'] == intent['pass']:
                        cleaned.update(report['cleaned'])
                        blocked.update(report['blocked'])
                missing = requested - cleaned
                conflicts = requested & cleaned & blocked
                skipped = missing & blocked
                unobserved = missing - blocked
                result = {'room': intent['room'], 'coverage': 'unknown'}
                if conflicts:
                    result['conflicting'] = sorted(conflicts)
                elif not missing:
                    result['coverage'] = 'complete'
                elif skipped and cleaned & requested:
                    result.update(coverage='partial', skipped=sorted(skipped))
                if unobserved:
                    result['unobserved'] = sorted(unobserved)
                self.assertEqual(result, case['expected'])
                facts = dict(recognized=True, full=not conflicts and not missing,
                             mixed=not conflicts and bool(skipped and cleaned & requested))
                self.assertEqual(evaluate_decision(decision, facts), {'return': result['coverage']})
