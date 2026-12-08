# SPDX-License-Identifier: MIT
import copy
from decimal import Decimal
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[3]
CORE_KINDS = {'download', 'install', 'configure', 'account', 'licence', 'purchase', 'subscription',
              'approval', 'hardware', 'wake', 'thaw', 'start', 'power-on', 'spin-up', 'attach'}


def seconds(step):
    times = [m['quantity'] for m in step['measures'] if m['unit'] == 's']
    return max(times, default=0)


def time_to_ready(offer):
    """Longest path through the step graph; None for a cycle or a missing step."""
    class InvalidStepGraph(ValueError):
        pass

    steps = {s['id']: s for s in offer['steps']}
    done, active = {}, set()

    def finish(sid):
        if sid in done:
            return done[sid]
        if sid in active or sid not in steps:
            raise InvalidStepGraph(sid)
        active.add(sid)
        done[sid] = seconds(steps[sid]) + max((finish(a) for a in steps[sid]['after']), default=0)
        active.discard(sid)
        return done[sid]

    try:
        return max((finish(sid) for sid in steps), default=0)
    except InvalidStepGraph:
        return None


def ready_draw(offer):
    draws = [p['draw']['quantity'] for p in offer.get('power', []) if p['state'] == 'ready']
    return min(draws, default=float('inf'))


def plan(entry, deadline, budget, understood=CORE_KINDS):
    """Reference planner from service-catalog.md. `budget` maps currency to Decimal.

    Returns (offer id, steps) or None; never executes.
    """
    ready = [o for o in entry['offers'] if o['availability']['state'] == 'ready']
    if ready:
        return ready[0]['id'], []
    candidates = []
    for offer in entry['offers']:
        if offer['availability']['state'] != 'activatable':
            continue
        if any(s['mustUnderstand'] and s['kind'] not in understood for s in offer['steps']):
            continue
        spend = {}
        for step in offer['steps']:
            cost = step.get('cost')
            if cost and cost['recurrence'] == 'once':
                spend[cost['currency']] = spend.get(cost['currency'], Decimal(0)) + Decimal(cost['amount'])
        wait = time_to_ready(offer)
        if wait is None or wait > deadline:
            continue
        if any(currency not in budget or amount > budget[currency] for currency, amount in spend.items()):
            continue
        candidates.append((ready_draw(offer), offer['id'], [s['id'] for s in offer['steps']]))
    if not candidates:
        return None
    _, chosen, steps = min(candidates)
    return chosen, steps


class ServiceCatalog(unittest.TestCase):
    def setUp(self):
        schema = json.loads((ROOT / 'spec/schemas/core/service-catalog-v1.schema.json').read_text())
        Draft202012Validator.check_schema(schema)
        self.check = Draft202012Validator(schema)
        self.doc = json.loads((ROOT / 'conformance/golden/service-catalog.json').read_text())
        self.check.validate(self.doc)
        self.entries = {e['id']['id']: e for e in self.doc['entries']}

    def invalid(self, mutate):
        doc = copy.deepcopy(self.doc)
        mutate(doc)
        return not self.check.is_valid(doc)

    def test_shape_rules(self):
        def both(d):
            d['entries'][0]['hardware'] = {'resource': {'mesh': 'home', 'id': 'x'}}
        def ready_with_steps(d):
            d['entries'][0]['offers'][0]['availability']['state'] = 'ready'
        def period_without_length(d):
            d['entries'][0]['offers'][0]['steps'][0]['cost']['recurrence'] = 'period'
        def bare_kind(d):
            d['entries'][0]['offers'][0]['steps'][0]['kind'] = 'mystery'
        def float_money(d):
            d['entries'][0]['offers'][0]['steps'][0]['cost']['amount'] = 19.99
        for mutate in (both, ready_with_steps, period_without_length, bare_kind, float_money):
            with self.subTest(mutate.__name__):
                self.assertTrue(self.invalid(mutate))

    def test_listing_does_not_mean_ready(self):
        game = self.entries['game']
        self.assertEqual(game['offers'][0]['availability']['state'], 'activatable')
        self.assertEqual(time_to_ready(game['offers'][0]), 900)
        self.assertEqual(plan(game, deadline=3600, budget={'GBP': Decimal('20')}),
                         ('desktop-install', ['buy', 'fetch', 'setup']))
        self.assertIsNone(plan(game, deadline=3600, budget={'GBP': Decimal('10')}))
        self.assertIsNone(plan(game, deadline=600, budget={'GBP': Decimal('20')}))

    def test_ready_offer_wins_and_planning_has_no_side_effects(self):
        photos = self.entries['photos']
        before = copy.deepcopy(photos)
        self.assertEqual(plan(photos, deadline=0, budget={}), ('cache', []))
        self.assertEqual(photos, before)
        photos['offers'] = [o for o in photos['offers'] if o['id'] != 'cache']
        self.assertEqual(plan(photos, deadline=300, budget={}), ('nas', ['thaw']))
        self.assertIsNone(plan(photos, deadline=60, budget={}))

    def test_hardware_and_opaque_extension_steps(self):
        gpu = self.entries['gpu']
        self.assertEqual(plan(gpu, deadline=30, budget={}), ('slot', ['power', 'link']))
        gpu['offers'][0]['steps'][1]['mustUnderstand'] = True
        self.assertIsNone(plan(gpu, deadline=30, budget={}))
        self.assertEqual(plan(gpu, deadline=30, budget={},
                              understood=CORE_KINDS | {'example.vendor/firmware-train'})[0], 'slot')

    def test_lowest_ready_draw_is_preferred(self):
        nas = self.entries['photos']['offers'][0]
        hungry = copy.deepcopy(nas) | {'id': 'big-server'}
        hungry['power'][1]['draw']['quantity'] = 200
        entry = {'offers': [hungry, nas]}
        self.assertEqual(plan(entry, deadline=300, budget={})[0], 'nas')

    def test_broken_step_graph_is_excluded(self):
        gpu = self.entries['gpu']
        gpu['offers'][0]['steps'][0]['after'] = ['link']
        self.assertIsNone(time_to_ready(gpu['offers'][0]))
        self.assertIsNone(plan(gpu, deadline=999, budget={}))
        gpu['offers'][0]['steps'][0]['after'] = ['missing']
        self.assertIsNone(plan(gpu, deadline=999, budget={}))

    def test_budget_is_per_currency(self):
        game = self.entries['game']
        self.assertIsNone(plan(game, deadline=3600, budget={'USD': Decimal('100')}))
        self.assertEqual(plan(game, deadline=3600, budget={'GBP': Decimal('19.99')})[0], 'desktop-install')

    def test_only_activatable_offers_are_planned(self):
        gpu = self.entries['gpu']
        for state in ('starting', 'unavailable', 'unknown'):
            gpu['offers'][0]['availability']['state'] = state
            with self.subTest(state):
                self.assertIsNone(plan(gpu, deadline=999, budget={}))

    def test_non_second_durations_do_not_count(self):
        offer = copy.deepcopy(self.entries['gpu']['offers'][0])
        offer['steps'][0]['measures'] = [{'quantity': 10, 'unit': 'min', 'basis': 'estimate'}]
        self.assertEqual(time_to_ready(offer), 5)
