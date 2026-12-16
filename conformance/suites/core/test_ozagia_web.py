# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator as Validator, ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from application_interaction import Application, schema


def load(name):
    return json.loads((ROOT / (name + '.json')).read_text())


class OzagiaWeb(unittest.TestCase):
    def setUp(self):
        self.service = load('spec/contracts/ozagia-console-draft-1')
        self.web = load('spec/contracts/ozagia-console-web-draft-1')
        self.app = load('conformance/golden/ozagia-application')
        self.model = Application(self.app, [self.service], load('conformance/golden/ozagia-hints'))

    def test_route_and_policy_coverage(self):
        document = schema('core/web-service-draft-1')
        Validator.check_schema(document)
        Validator(document).validate(self.web)
        self.assertEqual(set(self.web['routes']), set(self.service['operations']))
        self.assertEqual({t['operation'] for t in self.app['tasks'].values()}, set(self.web['routes']) - {'session'})
        for task in self.app['tasks'].values():
            op = self.service['operations'][task['operation']]
            if op['pattern'] == 'write':
                self.assertTrue(task['confirmation'])
                self.assertFalse(op['repeatSafe'])
        for op in self.service['operations'].values():
            Validator.check_schema(op['input'])
            Validator.check_schema(op['output'])

    def test_modes_never_invoke_and_identifiers_are_bounded(self):
        local = dict(schema='org.ozma.interaction/1', app_id='ozagia', revision='draft-1', kind='local')
        trace = [dict(local, slot='draft', value='Inspect project')]
        trace.extend(dict(local, slot='mode', value=m) for m in ('setup', 'project', 'agentic', 'auto'))
        self.assertEqual(self.model.replay(trace), ({'draft': 'Inspect project', 'mode': 'auto'}, {}))
        invocation = self.model.from_argv(['runs', 'inspect', '--', 'a' * 32], 'test')
        self.assertEqual(invocation['task'], 'agentic.inspect')
        for args in ({'id': 'a' * 32 + '\n'}, {'id': 'a' * 32, 'token': 'unexpected'}):
            with self.assertRaises(ValidationError):
                self.model.invoke('agentic.inspect', args, 'bad')
