# SPDX-License-Identifier: MIT
"""Python application task reader conformance against the registered schema."""
import copy
import json
import sys
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from application_interaction import APP, Application


FIXTURE = json.loads((ROOT / 'conformance/golden/application-interaction.json').read_text())
APPLICATION = FIXTURE['application']
CONTRACTS = FIXTURE['contracts']


class ApplicationTaskBinding(unittest.TestCase):
    def valid(self, app=None):
        app = APPLICATION if app is None else app
        Draft202012Validator(APP).validate(app)

    def construct(self, app=None):
        app = APPLICATION if app is None else app
        return Application(app, CONTRACTS)

    def task_change(self, task_id, field, value=...):
        app = copy.deepcopy(APPLICATION)
        task = app['tasks'][task_id]
        if value is ...:
            del task[field]
        else:
            task[field] = value
        return app

    def test_golden_schema_application_reader_and_json_roundtrip(self):
        self.valid()
        model = self.construct(copy.deepcopy(APPLICATION))
        record = dict(model.identity, schema='org.ozma.application/1',
                      tasks=model.tasks, state=model.slots)
        wire_roundtrip = json.loads(json.dumps(record))
        self.valid(wire_roundtrip)
        self.assertEqual(wire_roundtrip, APPLICATION)
        self.assertEqual(model.tasks, APPLICATION['tasks'])
        self.assertEqual(model.operations['nodes.list'], CONTRACTS[0]['operations']['list'])

    def test_renamed_operation_and_non_boolean_confirmation_fail_schema(self):
        renamed = self.task_change('nodes.list', 'operation', ...)
        renamed['tasks']['nodes.list']['operationName'] = 'list'
        with self.assertRaises(ValidationError):
            self.valid(renamed)
        with self.assertRaises(ValidationError):
            self.construct(renamed)

        for wrong in ('false', 0, None):
            bad = self.task_change('nodes.list', 'confirmation', wrong)
            with self.subTest(confirmation=wrong):
                with self.assertRaises(ValidationError):
                    self.valid(bad)
                with self.assertRaises(ValidationError):
                    self.construct(bad)

    def test_permissions_absent_empty_and_duplicate_schema_semantics(self):
        absent = self.task_change('nodes.list', 'permissions', ...)
        with self.assertRaises(ValidationError):
            self.valid(absent)
        with self.assertRaises(ValidationError):
            self.construct(absent)

        empty = self.task_change('nodes.list', 'permissions', [])
        self.valid(empty)
        self.assertEqual(self.construct(empty).tasks['nodes.list']['permissions'], [])

        duplicate = self.task_change('nodes.list', 'permissions', ['nodes.read', 'nodes.read'])
        with self.assertRaises(ValidationError):
            self.valid(duplicate)
        with self.assertRaises(ValidationError):
            self.construct(duplicate)

    def test_updates_absent_is_valid_but_empty_and_null_are_schema_invalid(self):
        absent = self.task_change('nodes.list', 'updates')
        self.valid(absent)
        self.assertNotIn('updates', self.construct(absent).tasks['nodes.list'])

        for present in ('', None):
            bad = self.task_change('nodes.inspect', 'updates', present)
            with self.subTest(updates=present):
                with self.assertRaises(ValidationError):
                    self.valid(bad)
                with self.assertRaises(ValidationError):
                    self.construct(bad)

    def test_empty_tasks_and_unknown_owner_enum_fail_registered_schema(self):
        empty_tasks = copy.deepcopy(APPLICATION)
        empty_tasks['tasks'] = {}
        with self.assertRaises(ValidationError):
            self.valid(empty_tasks)
        with self.assertRaises(ValidationError):
            self.construct(empty_tasks)

        unknown_owner = copy.deepcopy(APPLICATION)
        unknown_owner['state']['nodes']['owner'] = 'remote'
        with self.assertRaises(ValidationError):
            self.valid(unknown_owner)
        with self.assertRaises(ValidationError):
            self.construct(unknown_owner)

    def test_schema_valid_update_owner_and_output_mismatches_fail_semantic_join(self):
        local_owner = copy.deepcopy(APPLICATION)
        local_owner['state']['nodes']['owner'] = 'local'
        # This remains schema-valid and its value still matches the list output;
        # Application rejects the binding because updates must target service state.
        self.valid(local_owner)
        with self.assertRaisesRegex(ValueError, 'incompatible result binding'):
            self.construct(local_owner)

        mismatched_output = copy.deepcopy(APPLICATION)
        mismatched_output['state']['nodes']['value'] = {'type': 'object'}
        self.valid(mismatched_output)
        with self.assertRaisesRegex(ValueError, 'incompatible result binding'):
            self.construct(mismatched_output)


if __name__ == '__main__':
    unittest.main()
