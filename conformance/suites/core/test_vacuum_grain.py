# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import unittest
import sys

SDK = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SDK / 'tools'))
from contract_ir import evaluate_decision
from profile_reference import assess_cleaning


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
                result, facts = assess_cleaning(intent, case.get('requested', intent['requested']), case['reports'])
                self.assertEqual(result, case['expected'])
                self.assertEqual(evaluate_decision(decision, facts), {'return': result['coverage']})
